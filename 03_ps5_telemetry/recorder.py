"""
Records F1 25 telemetry sent by the game (PS5) over Wi-Fi and saves it to a CSV file.

Run:   python3 recorder.py
Stop:  Ctrl + C
"""
import csv
import os
import socket
import struct
import time
from datetime import datetime

PORT = 20777        # must match "UDP Port" in the game's telemetry settings

# ---------- Packet layouts (F1 25 UDP spec) ----------
# '<' = little-endian. Letters: B = uint8, b = int8, H = uint16, I = uint32, Q = uint64, f = float
HEADER = struct.Struct('<HBBBBBQfIIBB')                     # 29 bytes, at the start of every packet
TELEMETRY_CAR = struct.Struct('<HfffBbHBBH4H4B4BH4f4B')     # 60 bytes per car
MOTION_CAR_SIZE = 60
LAP_CAR_SIZE = 57
STATUS_CAR_SIZE = 55
STATUS_ERS = struct.Struct('<fBfff')        # ERS store, deploy mode, harvested MGU-K, MGU-H, deployed (from byte 37)

PARTICIPANT_SIZE = 57
NUM_CARS = 22

MOTION, SESSION, LAP_DATA, EVENT, PARTICIPANTS, TELEMETRY, CAR_STATUS = 0, 1, 2, 3, 4, 6, 7   # packet IDs we use
EXPECTED_SIZE = {MOTION: 1349, LAP_DATA: 1285, PARTICIPANTS: 1284, TELEMETRY: 1352, CAR_STATUS: 1239}
RACE_SESSIONS = (15, 16, 17)    # session types for Race, Race 2, Race 3 (the gaps to other cars only mean something there)

TRACKS = {0: 'Melbourne', 2: 'Shanghai', 3: 'Bahrain', 4: 'Barcelona', 5: 'Monaco', 6: 'Montreal',
          7: 'Silverstone', 9: 'Hungaroring', 10: 'Spa', 11: 'Monza', 12: 'Singapore', 13: 'Suzuka',
          14: 'Abu Dhabi', 15: 'Austin', 16: 'Interlagos', 17: 'Austria', 19: 'Mexico', 20: 'Baku',
          26: 'Zandvoort', 27: 'Imola', 29: 'Jeddah', 30: 'Miami', 31: 'Las Vegas', 32: 'Qatar'}

COLUMNS = ['session_time', 'frame', 'lap', 'sector', 'lap_distance', 'lap_time_s', 'speed', 'throttle', 'brake', 'steer', 'gear',
           'rpm', 'drs', 'x', 'y', 'z', 'tyre_temp_rl', 'tyre_temp_rr', 'tyre_temp_fl',
           'tyre_temp_fr', 'lap_invalid', 'track',
           'ers_store_mj', 'ers_mode', 'ers_deployed_mj', 'ers_harvested_mj']   # ERS: battery, mode, used and recovered this lap


def fmt_time(ms):
    """88123 ms -> '1:28.123'"""
    return f'{ms // 60000}:{(ms % 60000) / 1000:06.3f}'


class Recorder:
    def __init__(self, path, on_sample=None):
        self.path = path
        self.on_sample = on_sample  # optional: a function that gets every sample (used by the dashboard)
        self.last_lap_s = None
        self.file = None          # created when the first sample arrives
        self.writer = None
        self.rows = 0
        self.pos = (0.0, 0.0, 0.0)
        self.lap = None           # (lap number, sector, lap distance, lap time, invalid)
        self.ers = [None] * 4     # store MJ, deploy mode, deployed MJ, harvested MJ (empty until the first Car Status packet)
        self.last_lap_num = None
        self.track = 'unknown'
        self.race = False
        self.warned = set()
        # every car in the session, for the Drivers widget (not saved in the recording)
        self.car_pos = [None] * NUM_CARS    # (x, -z) like the map
        self.car_lap = [None] * NUM_CARS    # (race position, gap to the car ahead in s, in the pits, still racing)
        self.car_who = [None] * NUM_CARS    # (short name, colour)
        self.lights = None                  # race start: 1-5 red lights on, 0 = lights out, None = no start happening
        self.lights_out_at = 0.0

    def warn(self, key, msg):
        if key not in self.warned:          # print each warning only once
            self.warned.add(key)
            print('WARNING:', msg)

    def handle(self, data):
        if len(data) < HEADER.size:
            return
        fmt, *_, packet_id, _uid, session_time, frame, _overall, player, _p2 = HEADER.unpack_from(data)
        if fmt != 2025:
            self.warn('format', f'Packet format is {fmt}. Set "UDP Format" to 2025 in the game.')
            return
        if packet_id in EXPECTED_SIZE and len(data) != EXPECTED_SIZE[packet_id]:
            self.warn(packet_id, f'Packet {packet_id} is {len(data)} bytes, expected '
                                 f'{EXPECTED_SIZE[packet_id]}. Send this line to Claude.')
            return

        if packet_id == MOTION:
            off = HEADER.size + player * MOTION_CAR_SIZE
            self.pos = struct.unpack_from('<fff', data, off)            # world X, Y, Z
            for i in range(NUM_CARS):
                x, _, z = struct.unpack_from('<fff', data, HEADER.size + i * MOTION_CAR_SIZE)
                self.car_pos[i] = (round(x, 1), round(-z, 1))

        elif packet_id == SESSION:
            track_id = struct.unpack_from('<b', data, HEADER.size + 7)[0]
            self.race = data[HEADER.size + 6] in RACE_SESSIONS
            self.track = TRACKS.get(track_id, f'track_{track_id}')

        elif packet_id == LAP_DATA:
            off = HEADER.size + player * LAP_CAR_SIZE
            last_ms, current_ms = struct.unpack_from('<II', data, off)
            distance = struct.unpack_from('<f', data, off + 20)[0]
            lap_num = data[off + 33]
            sector = data[off + 36] + 1                                 # game counts 0, 1, 2
            invalid = data[off + 37]
            if self.last_lap_num is not None and lap_num > self.last_lap_num:
                print(f'Lap {self.last_lap_num} finished: {fmt_time(last_ms)}')
            if last_ms:
                self.last_lap_s = last_ms / 1000
            self.last_lap_num = lap_num
            self.lap = (lap_num, sector, distance, current_ms / 1000, invalid)
            for i in range(NUM_CARS):
                o = HEADER.size + i * LAP_CAR_SIZE
                gap_ms = struct.unpack_from('<H', data, o + 14)[0] + data[o + 16] * 60000   # to the car ahead: ms part + minutes part
                # byte 32 race position, 34 pit status (0 = on track), 45 result status (2 = racing, 3 = finished)
                self.car_lap[i] = (data[o + 32], gap_ms / 1000, data[o + 34] > 0, data[o + 45] in (2, 3))

        elif packet_id == EVENT and len(data) >= HEADER.size + 5:
            code = data[HEADER.size:HEADER.size + 4]                   # 4 letters say what happened
            if code == b'STLG':                                         # start lights: one more red light came on
                self.lights = data[HEADER.size + 4]                     # how many are on now
            elif code == b'LGOT':                                       # lights out: go!
                self.lights, self.lights_out_at = 0, time.time()

        elif packet_id == PARTICIPANTS:
            for i in range(NUM_CARS):
                o = HEADER.size + 1 + i * PARTICIPANT_SIZE              # +1: the number of active cars comes first
                name = data[o + 7:o + 39].split(b'\0')[0].decode('utf-8', 'replace').strip()
                short = name.split()[-1][:3].upper() if name else f'#{data[o + 5]}'   # VERSTAPPEN -> VER, or the car number
                r, g, b = data[o + 45:o + 48]                          # the car's first livery colour
                colour = f'#{r:02x}{g:02x}{b:02x}' if data[o + 44] and r + g + b > 150 else '#a1a1aa'   # too dark to see: grey
                self.car_who[i] = (short, colour)

        elif packet_id == CAR_STATUS:
            store, mode, harv_k, harv_h, deployed = STATUS_ERS.unpack_from(data, HEADER.size + player * STATUS_CAR_SIZE + 37)
            # the game reports joules: 4,000,000 J = 4 MJ = a full battery
            self.ers = [round(store / 1e6, 3), mode, round(deployed / 1e6, 3), round((harv_k + harv_h) / 1e6, 3)]

        elif packet_id == TELEMETRY and self.lap is not None:
            t = TELEMETRY_CAR.unpack_from(data, HEADER.size + player * TELEMETRY_CAR.size)
            speed, throttle, steer, brake, gear, rpm, drs = t[0], t[1], t[2], t[3], t[5], t[6], t[7]
            tyres = t[14:18]                                            # surface temps RL, RR, FL, FR
            lap_num, sector, distance, lap_time, invalid = self.lap
            row = [round(session_time, 3), frame, lap_num, sector, round(distance, 1),
                   round(lap_time, 3), speed, round(throttle, 3),
                   round(brake, 3), round(steer, 3), gear, rpm, drs,
                   *(round(v, 1) for v in self.pos), *tyres, invalid, self.track, *self.ers]
            self.write(row)
            if self.on_sample:                                          # live dashboard
                sample = dict(zip(COLUMNS, row))
                sample.update(rev_pct=t[8], brake_temps=list(t[10:14]), tyre_inner=list(t[18:22]),
                              engine_temp=t[22], tyre_pressure=[round(v, 1) for v in t[23:27]],
                              last_lap_s=self.last_lap_s, cars=self.field(player), race=self.race)
                if self.lights == 0 and time.time() - self.lights_out_at > 3:
                    self.lights = None                                  # 3 s after lights out the start is over
                sample['lights'] = self.lights
                self.on_sample(sample)

    def field(self, player):
        """Everyone still racing: where they are, their position and gap, and who they are."""
        cars = []
        for i in range(NUM_CARS):
            if self.car_pos[i] is None or self.car_lap[i] is None or self.car_who[i] is None:
                continue
            position, gap, pit, racing = self.car_lap[i]
            if not racing or position == 0:
                continue
            short, colour = self.car_who[i]
            cars.append({'x': self.car_pos[i][0], 'y': self.car_pos[i][1], 'pos': position, 'gap': gap,
                         'pit': pit, 'code': short, 'colour': colour, 'me': i == player})
        return cars

    def write(self, row):
        if self.file is None:
            self.file = open(self.path, 'w', newline='')
            self.writer = csv.writer(self.file)
            self.writer.writerow(COLUMNS)
            print('Receiving data from the game. Recording...')
        self.writer.writerow(row)
        self.rows += 1
        if self.rows % 60 == 0:
            self.file.flush()               # save to disk about once a second

    def close(self):
        if self.file:
            self.file.close()


def main():
    folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'laps')
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, datetime.now().strftime('session_%Y-%m-%d_%H-%M-%S.csv'))

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)    # UDP socket
    sock.bind(('', PORT))                                      # listen on every network interface
    sock.settimeout(1.0)                                       # wake up every second so Ctrl+C works

    rec = Recorder(path)
    print(f'Listening on port {PORT}. Start driving in the game. Press Ctrl+C to stop.')
    seconds_waiting = 0
    try:
        while True:
            try:
                data, _ = sock.recvfrom(2048)
            except socket.timeout:
                seconds_waiting += 1
                if rec.rows == 0 and seconds_waiting % 10 == 0:
                    print('Still waiting for data from the PS5...')
                continue
            rec.handle(data)
    except KeyboardInterrupt:
        pass
    finally:
        rec.close()
        sock.close()
        print(f'\nSaved {rec.rows} samples to {path}' if rec.rows else '\nNo data received.')


if __name__ == '__main__':
    main()
