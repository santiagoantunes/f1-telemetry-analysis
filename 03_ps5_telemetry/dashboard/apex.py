"""
Apex: ask anything about the game, your driving or real F1.

How it works:
1. Python finds the facts: glossary entries that match the question, your live data, your session.
2. A small local model (Ollama, qwen2.5:3b) writes the answer from those facts. If the question is about
   real results or a championship, the model asks for them with a tool and Python fetches them from FastF1.
3. No Ollama running? Term questions are still answered straight from the glossary.

The model only words the answer: every number comes from Python, so it can't invent lap times.
Tools the model can call: f1_results (one session) and f1_standings (a championship).
Memory: 'remember …' saves a note to apex_notes.txt, 'forget …' removes notes; notes go with every question.
"""
import json
import os
import re
import threading
import urllib.error
from datetime import date
import urllib.request

OLLAMA_URL = os.environ.get('OLLAMA_URL', 'http://localhost:11434')
MODEL = os.environ.get('APEX_MODEL', 'qwen2.5:3b')     # ~2 GB; unloaded 2 min after the last question
KEEP_ALIVE = '2m'

# ---------------------------------------------------------------- notes (Apex's memory)
# One note per line in a plain text file: "2027-01-01 · brake at the 100 m board for T17 at Miami".
# You can open and edit it yourself. Every question gets the newest notes as facts.
NOTES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'apex_notes.txt')
NOTES_IN_PROMPT = 40                                   # newest 40 notes, so the prompt stays small
_notes_lock = threading.Lock()


def load_notes():
    if not os.path.exists(NOTES_PATH):
        return []
    with open(NOTES_PATH, encoding='utf-8') as f:
        return [line.strip() for line in f if line.strip()]


def add_note(text):
    line = f'{date.today().isoformat()} · {text.strip()}'
    with _notes_lock, open(NOTES_PATH, 'a', encoding='utf-8') as f:
        f.write(line + '\n')
    return line


def forget_notes(word):
    """Remove every note containing this text (any case). Returns how many were removed."""
    with _notes_lock:
        notes = load_notes()
        keep = [n for n in notes if word.lower() not in n.lower()]
        with open(NOTES_PATH, 'w', encoding='utf-8') as f:
            f.writelines(n + '\n' for n in keep)
    return len(notes) - len(keep)


def note_command(question):
    """'remember …' saves a note, 'forget …' removes notes. Handled here, without the model."""
    m = re.match(r'^\s*(?:please\s+)?remember(?:\s+that)?[\s:,]+(.+)$', question, re.I | re.S)
    if m:
        add_note(m.group(1))
        return {'answer': f'Saved. I\'ll remember: {m.group(1).strip()}', 'used': ['notes']}
    m = re.match(r'^\s*forget[\s:,]+(.+)$', question, re.I | re.S)
    if m:
        word = m.group(1).strip().rstrip('.!')
        if word.lower() in ('everything', 'all', 'all notes', 'all my notes'):
            n = forget_notes('')                              # every note contains ''
            return {'answer': f'Removed all your notes ({n}).', 'used': ['notes']}
        if len(word) < 3 or word.lower() in ('it', 'that', 'this', 'that note', 'this note'):
            return {'answer': 'Which note? Say "forget" and a word from it, for example "forget T17".', 'used': ['notes']}
        n = forget_notes(word)
        return {'answer': f'Removed {n} note{"s" if n != 1 else ""} mentioning "{word}".' if n
                else f'I have no notes mentioning "{word}".', 'used': ['notes']}
    return None

# ---------------------------------------------------------------- glossary
# (words that point to it, the answer). Setup advice follows EA's F1 25 setup guide.
GLOSSARY = [
    (['front wing', 'rear wing', 'wing', 'downforce', 'aero'],
     'Wings (aero): more wing angle = more downforce, so more grip in corners, but more drag and a lower top speed. '
     'Low wing for long straights (Monza, Las Vegas), high wing for twisty tracks (Monaco, Hungary). '
     'More front wing than rear makes the car turn in harder; more rear wing makes it more stable.'),
    (['differential', 'diff'],
     'Differential: controls how freely the two rear wheels spin at different speeds. There are two settings: '
     'on-throttle (when accelerating) and off-throttle (when lifting). More lock = more stable and better traction, '
     'less lock = the car turns more easily but is easier to spin the wheels.'),
    (['on throttle', 'on-throttle', 'differential', 'diff'],
     'Differential on-throttle: how much the two rear wheels are locked together while you accelerate. '
     'Higher = better traction in a straight line, but more understeer on corner exit and the rear can snap once it lets go. '
     'Lower = the car rotates more easily on exit, but the inside wheel spins up more.'),
    (['off throttle', 'off-throttle', 'differential', 'diff'],
     'Differential off-throttle: the same lock, but when you lift off or coast into a corner. '
     'Higher = more stable on entry but more understeer; lower = sharper turn-in, but the rear can get loose as you brake and turn.'),
    (['engine braking'],
     'Engine braking: how much the engine slows the car when you lift off. Higher helps slow the car but can unsettle the rear on corner entry.'),
    (['brake bias', 'bias', 'brake balance'],
     'Brake bias: the share of braking force at the front wheels (for example 56% front). '
     'More front = the fronts lock first, stable but more understeer on entry; less front = the car rotates on entry, '
     'but the rears can lock and spin you. Most setups sit around 52 to 58%.'),
    (['brake pressure'],
     'Brake pressure: how much braking force you get at 100% pedal. Higher stops the car sooner but locks the wheels more easily. '
     'Lower it if you keep locking up, especially on a controller.'),
    (['camber'],
     'Camber: how much the top of the tyre leans in toward the car. More negative camber = more grip in corners, '
     'but less grip when braking and accelerating in a straight line, and more wear on the inside edge.'),
    (['toe', 'toe-out', 'toe-in'],
     'Toe: whether the front of the tyres points in or out, seen from above. Front toe-out = sharper turn-in; '
     'rear toe-in = more stable rear. More toe in either direction adds drag and tyre wear.'),
    (['suspension', 'springs', 'stiffness'],
     'Suspension: stiffer = quicker response and a more stable platform for the aero, but worse over bumps and kerbs. '
     'Softer at one end gives that end more grip: softer front helps the front bite, softer rear helps traction.'),
    (['anti-roll', 'anti roll', 'roll bar', 'arb'],
     'Anti-roll bars: how much the car leans in corners. Stiffer front bar = more understeer; stiffer rear bar = more oversteer.'),
    (['ride height'],
     'Ride height: lower = more downforce and less drag, but the car can bottom out over bumps and kerbs. '
     'Raise it if the car hits the ground or bounces over kerbs.'),
    (['tyre pressure', 'tire pressure', 'pressure'],
     'Tyre pressure: higher = better straight-line speed and quicker warm-up, but less grip and more overheating. '
     'Lower = more grip and steadier temperatures, with a little more rolling resistance.'),
    (['tyre temp', 'tire temp', 'temperature', 'temp', 'overheat', 'overheating', 'too hot', 'cold'],
     'Tyre temperature: the dashboard rings show surface temperature. Roughly: under 75°C is cold (less grip), '
     '75 to 100°C is the working window, above 110°C is overheating (grip drops and wear goes up). '
     'Wheelspin and sliding heat the rears; lockups and understeer heat the fronts.'),
    (['compound', 'soft', 'medium', 'hard', 'tyre', 'tire'],
     'Tyre compounds: Soft is the fastest but wears fastest, Medium is the middle, Hard is slowest but lasts longest. '
     'In a short race with no stop, Softs are usually best.'),
    (['ers', 'battery', 'deploy', 'harvest', 'overtake mode', 'hotlap'],
     'ERS (Energy Recovery System): the battery stores up to 4 MJ and you can deploy up to 4 MJ per lap. '
     'It recharges mainly under braking. Deploy modes in the game: None, Medium (balanced), Hotlap (strong, drains fast) '
     'and Overtake (maximum power). Best use: short bursts leaving slow corners onto long straights.'),
    (['drs'],
     'DRS (Drag Reduction System): a flap in the rear wing opens on marked straights to cut drag and add top speed. '
     'In a race you can only use it within 1 second of the car ahead. The 2026 cars replace it with active aero.'),
    (['fuel'],
     'Fuel: more fuel = a heavier, slower car. For a race carry the distance plus about one extra lap.'),
    (['understeer'],
     'Understeer: the front tyres lose grip first and the car runs wide. Fixes: brake earlier, turn in more gently, '
     'less front brake bias, more front wing, softer front anti-roll bar.'),
    (['oversteer'],
     'Oversteer: the rear tyres lose grip first and the back steps out. Fixes: smoother throttle, lower on-throttle diff, '
     'more rear wing, softer rear anti-roll bar.'),
    (['trail braking', 'trail brake'],
     'Trail braking: easing off the brake gradually while you start turning, instead of releasing it all before the corner. '
     'It keeps weight on the front tyres so the car turns in better.'),
    (['the apex', 'an apex', 'apexes', 'apexing'],             # plain 'apex' is usually the assistant's name
     'Apex: the point where the car is closest to the inside of a corner, usually where your speed is lowest. '
     'A late apex lets you get on the throttle earlier on the exit.'),
    (['lift and coast', 'lift'],
     'Lift and coast: lifting off the throttle just before the braking zone to save fuel and brakes. '
     'On the dashboard map, yellow means you were lifting.'),
    (['track limit', 'invalid', 'corner cut'],
     'Track limits: all four wheels off the track invalidates the lap. Cutting the last corners can also cancel the next lap.'),
    (['theoretical best'],
     'Theoretical best: your best sector 1 + best sector 2 + best sector 3 from valid laps. '
     'The gap to your best lap is time you have already shown you can do.'),
    (['delta'],
     'Delta: how far ahead (−, green) or behind (+, red) you are compared to your reference or ghost lap, at this point of the track. '
     'Delta is also the name of the live coach.'),
    (['consistency', 'time to find'],
     'Consistency: how much your valid lap times vary. "Time to find" per corner is your average time through it minus your best.'),
]


def mentions(q, word):
    """Whole-word match, plurals allowed: 'ers' matches 'ERS' but not 'drivers', 'tyre' matches 'tyres'."""
    return re.search(rf'\b{re.escape(word)}(s|es)?\b', q) is not None


def glossary_hits(question, limit=3):
    """Glossary entries whose words appear in the question (best match first: 'differential on throttle' picks the on-throttle entry)."""
    q = question.lower()
    found = []
    for words, text in GLOSSARY:
        best = sum(len(w) for w in words if mentions(q, w))      # more matching words = better match
        if best:
            found.append((best, text))
    found.sort(key=lambda x: -x[0])
    return [t for _, t in found[:limit]]


# ---------------------------------------------------------------- real results (the one tool)
TOOLS = [{
    'type': 'function',
    'function': {
        'name': 'f1_results',
        'description': 'Official results of a real F1 session: positions, drivers, teams and times.',
        'parameters': {
            'type': 'object',
            'properties': {
                'year': {'type': 'integer', 'description': 'Season, for example 2026'},
                'event': {'type': 'string', 'description': 'Grand Prix or circuit name, for example Miami'},
                'session': {'type': 'string', 'enum': ['Q', 'R', 'S', 'SQ', 'FP1', 'FP2', 'FP3'],
                            'description': 'Q = qualifying, R = race, S = sprint, SQ = sprint qualifying'},
            },
            'required': ['year', 'event', 'session'],
        },
    },
}, {
    'type': 'function',
    'function': {
        'name': 'f1_standings',
        'description': 'Championship standings of a real F1 season (who won or leads the title, points, wins).',
        'parameters': {
            'type': 'object',
            'properties': {
                'year': {'type': 'integer', 'description': 'Season, for example 2008'},
                'kind': {'type': 'string', 'enum': ['drivers', 'constructors'],
                         'description': 'drivers = drivers championship, constructors = teams championship'},
            },
            'required': ['year'],
        },
    },
}]


def f1_results(year, event, session='R'):
    """Classification from FastF1, as short text lines."""
    import fastf1
    s = fastf1.get_session(int(year), str(event), str(session).upper())
    s.load(laps=False, telemetry=False, weather=False, messages=False)
    quali_like = 'Race' not in s.name and s.name != 'Sprint'
    res = s.results.copy()
    note = ''
    if res['Position'].isna().all() and quali_like:
        # the results service didn't answer: rank by each driver's fastest lap instead
        s.load(laps=True, telemetry=False, weather=False, messages=False)
        fastest = s.laps.groupby('Driver')['LapTime'].min()
        res['Best'] = res['Abbreviation'].map(fastest)
        res = res.sort_values('Best')
        res['Position'] = range(1, len(res) + 1)
        note = ' (order by fastest lap)'
    lines = [f'{s.event["EventName"]} {s.event.year} · {s.name}{note}']
    for _, r in res.iterrows():
        pos = r.get('Position')
        pos = int(pos) if pos == pos and pos is not None else '–'
        best = r.get('Best') if 'Best' in r else None
        if best is None and quali_like:
            best = next((r[c] for c in ('Q3', 'Q2', 'Q1') if c in r and r[c] == r[c]), None)
        t = f' · {str(best)[10:19].lstrip("0")}' if best is not None and best == best else (f' · {r["Status"]}' if r.get('Status') else '')
        lines.append(f'P{pos} {r["Abbreviation"]} ({r["FullName"]}, {r["TeamName"]}){t}')
    return '\n'.join(lines)


def f1_standings(year, kind='drivers'):
    """Championship table after the last round of a season (the final table for past seasons)."""
    from fastf1.ergast import Ergast
    ergast = Ergast()
    teams = kind == 'constructors'
    res = (ergast.get_constructor_standings if teams else ergast.get_driver_standings)(season=int(year), round='last')
    if not res.content or res.content[0].empty:
        return f'No standings found for {year}.'
    table = res.content[0].head(10)
    lines = [f'{year} {"constructors" if teams else "drivers"} championship standings after the last round:']
    for _, r in table.iterrows():
        who = r['constructorName'] if teams else f"{r['givenName']} {r['familyName']} ({', '.join(r['constructorNames'])})"
        lines.append(f"P{int(r['position'])} {who} · {r['points']:g} pts · {int(r['wins'])} wins")
    return '\n'.join(lines)


TOOL_FUNCTIONS = {'f1_results': f1_results, 'f1_standings': f1_standings}


# ---------------------------------------------------------------- the model
SYSTEM = (
    "You are Apex, the assistant in Santiago's F1 25 telemetry dashboard. Answer in 1 to 4 short sentences, plain English. "
    "Use only the facts given to you or returned by the f1_results tool. Never make up numbers, results or lap times. "
    "If the facts don't cover the question, say you don't know. "
    "Real F1 questions: for one session (who won a race, who was on pole, where a driver finished) call f1_results; "
    "for a championship or title (who won the 2008 championship, who leads the standings) call f1_standings. "
    "Use only the year and event the question names: the live data is about Santiago's game, not real F1. "
    "If a tool says LOOKUP FAILED, say you couldn't look it up, never that it didn't exist. "
    "Santiago's saved notes are true for him: use them when they fit the question. "
    "If he asks what you remember, list the notes."
)


def ollama_chat(messages, tools=None):
    body = {'model': MODEL, 'messages': messages, 'stream': False, 'keep_alive': KEEP_ALIVE,
            'options': {'temperature': 0.2, 'num_ctx': 4096}}
    if tools:
        body['tools'] = tools
    req = urllib.request.Request(f'{OLLAMA_URL}/api/chat', data=json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())['message']


def ask(question, live=None, session=None, history=()):
    """Returns {'answer': text, 'used': ['glossary' and/or 'FastF1'], 'offline': True if Ollama wasn't reachable}.
    Live data and the session summary are always given to the model, so they aren't listed."""
    command = note_command(question)
    if command:
        return command
    hits = glossary_hits(question)
    facts, used = [], []
    notes = load_notes()[-NOTES_IN_PROMPT:]
    if notes:
        facts.append("Santiago's saved notes (things he asked you to remember):\n" + '\n'.join(notes))
    if hits:
        facts.append('Glossary:\n' + '\n'.join(hits)); used.append('glossary')
    if live:
        facts.append('Live data right now: ' + live)
    if session:
        facts.append('This session: ' + session)

    messages = [{'role': 'system', 'content': SYSTEM}]
    for turn in list(history)[-4:]:                              # the last couple of questions, for follow-ups
        if turn.get('role') in ('user', 'assistant') and turn.get('content'):
            messages.append({'role': turn['role'], 'content': str(turn['content'])[:600]})
    messages.append({'role': 'user', 'content': ('\n\n'.join(facts) + '\n\nQuestion: ' if facts else '') + question})

    try:
        msg = ollama_chat(messages, TOOLS)
        for _ in range(2):                                       # at most two tool rounds
            calls = msg.get('tool_calls') or []
            if not calls:
                break
            messages.append(msg)
            for call in calls:
                fn = call.get('function', {})
                args = fn.get('arguments') or {}
                if isinstance(args, str):
                    args = json.loads(args or '{}')
                tool = TOOL_FUNCTIONS.get(fn.get('name'))
                try:
                    result = tool(**args) if tool else 'LOOKUP FAILED: unknown tool.'
                    used.append('FastF1')
                except Exception as e:
                    result = f'LOOKUP FAILED: {e}'
                messages.append({'role': 'tool', 'content': result[:3500]})
            msg = ollama_chat(messages, TOOLS)
        answer = (msg.get('content') or '').strip() or "I couldn't find an answer to that."
        return {'answer': answer, 'used': sorted(set(used))}
    except urllib.error.HTTPError as e:
        if e.code == 404:                                        # Ollama runs, but the model isn't downloaded
            return offline(hits, f'Apex needs the model once: run  ollama pull {MODEL}  in the terminal.', question)
        return offline(hits, f'Ollama answered with an error ({e.code}).', question)
    except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
        return offline(hits, 'Apex\'s AI is off: open the Ollama app to ask free questions.', question)


def offline(hits, note, question=''):
    """No model: answer from the glossary if we can, and say how to turn the AI on."""
    if re.search(r'\bwhat do you remember\b|\bmy notes\b|\bshow (me )?(your|my|the) notes\b', question, re.I):
        notes = load_notes()
        return {'answer': '\n'.join(notes) if notes else 'No notes yet. Start a message with "remember" to save one.',
                'used': ['notes'], 'note': note, 'offline': True}
    if hits:
        return {'answer': hits[0], 'used': ['glossary'], 'note': note, 'offline': True}
    return {'answer': note, 'used': [], 'offline': True}


def live_summary(s, ghost=None):
    """One line about the car right now, for the model."""
    if not s:
        return None
    parts = [f"track {s.get('track')}", f"lap {s.get('lap')}", f"{round(s.get('speed', 0))} km/h", f"gear {s.get('gear')}"]
    if s.get('delta') is not None:
        parts.append(f"delta {s['delta']:+.3f} s")
    if s.get('ers_store_mj') is not None:
        parts.append(f"ERS battery {s['ers_store_mj'] / 4 * 100:.0f}%")
    temps = [s.get(f'tyre_temp_{w}') for w in ('fl', 'fr', 'rl', 'rr')]
    if all(t is not None for t in temps):
        parts.append('tyre surface temps FL/FR/RL/RR ' + '/'.join(f'{t:.0f}' for t in temps) + '°C')
    if s.get('session_best'):
        parts.append(f"session best {s['session_best']:.3f} s")
    if ghost and ghost.get('status') == 'ready':
        parts.append(f"racing ghost {ghost.get('title') or ghost.get('label')}")
    return ', '.join(parts)


def session_summary(sess, fmt):
    """A few facts from the Session tab, for the model."""
    if not sess or sess.get('error') or not sess.get('best'):
        return None
    out = [f"{sess['track']}: {sess['valid']} valid of {sess['total']} laps",
           f"best {fmt(sess['best']['time'])} (lap {sess['best']['lap']})",
           f"theoretical best {fmt(sess['theoretical'])}", f"average {fmt(sess['average'])}"]
    corners = sess.get('corners') or []
    if corners:
        out.append('most time to find: ' + ', '.join(f"{c['Corner']} {c['Time to find (s)']:.3f} s" for c in corners[:3]))
    return '; '.join(out)
