"""Screen control: an agent of its own that looks at the user's real screen and, if the user allowed it, clicks and types there, in the window in front.

Off by default. dpi, win, capture, scale, uia and marks look; glow shows it on the screen; inputs, clip and real act; effect sees whether that did anything; takeover notices the user's own hands; policy, kill, guard and audit keep it safe; agent is the loop.
"""
import os, re

from . import agent, audit, dpi, kill, policy

MODES = ('off', 'look', 'control')
STEPS_MOST, SECONDS_MOST = 60, 900
DEFAULTS = {'mode': 'off', 'steps': 25, 'seconds': 300, 'ask': 'risky', 'keep': False, 'think': False, 'glow': True, 'blocked': [], 'confirmed': False}
SETTINGS = dict(DEFAULTS)
SCREEN = [None]  # the real screen, made when it is first needed

_int, _str = {'type': 'integer'}, {'type': 'string'}
_plan = {**_str, 'description': 'One sentence: what the last result shows and what you do next.'}
_region = {'type': 'array', 'items': _int, 'description': 'zoom: [x0, y0, x1, y1] in picture coordinates'}
_window = {**_int, 'description': 'switch_window: the number from "Other open windows". That window comes to the front on the real screen'}


def _actions(names, props):
    return {'type': 'array', 'description': 'Ordered list of actions.', 'items': {
        'type': 'object', 'required': ['action'], 'properties': {'action': {**_str, 'enum': list(names)}, 'text': {**_str, 'description': 'switch_window without a number: part of the title, or the program, such as chrome'}, **props, 'window': _window, 'region': _region, 'ms': {**_int, 'description': 'wait, hold_key: milliseconds'}}}}

_done = {'role': 'screen', 'need': ['result'], 'title': 'Finish', 'props': {'result': _str, 'ok': {'type': 'boolean'}},
         'about': 'The task is finished, or cannot be finished. Say which, and what is on the screen now.'}
TOOLS = {  # by mode: what the screen agent can call, and nothing else
    'look': {'computer_actions': {'role': 'screen', 'need': ['actions'], 'title': 'Screen actions', 'about': 'Do these actions in order, then look at the screen again.',
                                  'props': {'plan': _plan, 'actions': _actions(policy.LOOK, {})}}, 'done': _done},
    'control': {'computer_actions': {
        'role': 'screen', 'need': ['actions'], 'title': 'Screen actions',
        'about': 'Do these actions in order, then look at the screen again. Use at most 6. Put typing and form filling in one call. '
                 'For words and sentences use type or element_type: the text is pasted in one go. Use key and hold_key for shortcuts, menus and single keys. '
                 'End a batch at any action that opens a window or page, because what you see would be out of date.',
        'props': {'plan': _plan, 'actions': _actions(policy.ACTIONS, {
            'element': {**_int, 'description': 'Number printed on the picture and in the list. Use this whenever the item has one.'},
            'name': {**_str, 'description': 'With element: the name of that item exactly as in the list. The app checks that both fit.'}, 'x': _int, 'y': _int,
            'text': {**_str, 'description': 'type, element_type: the text. It goes on the clipboard and is pasted in one go, the best way for words and sentences. element_type replaces what is in a field. open_app: the name in the Start menu. open_url: the web address. switch_window without a number: part of the title, or the program, such as chrome'},
            'by_key': {'type': 'boolean', 'description': 'type, element_type: press a key for each character instead of pasting. Only where the program must react to each key, such as a game, a calculator or a field that suggests while you type'},
            'keys': {**_str, 'description': 'key, hold_key: for example ctrl+s, enter, tab, alt+tab. With a click: ctrl, shift or alt held down'},
            'repeat': {**_int, 'description': 'key: how many times'}, 'dx': _int, 'dy': {**_int, 'description': 'scroll: notches, negative is up'},
            'path': {'type': 'array', 'items': {'type': 'object', 'properties': {'x': _int, 'y': _int}}, 'description': 'drag: the points, in picture coordinates'}})}}, 'done': _done},
}


def clean(b, now, auto=False):
    """New settings from what the page sent. ValueError in words for the user. Control needs a clear yes once; the app's Auto mode is one."""
    s = {**now}
    if 'mode' in b:
        if b['mode'] not in MODES: raise ValueError('Screen control must be off, look or control.')
        if b['mode'] == 'control' and not s['confirmed']:
            if b.get('confirm') is not True and not auto: raise ValueError('Confirm first that the AI may click and type in other apps.')
            s['confirmed'] = True
        s['mode'] = b['mode']
    for k, most, low, name in (('steps', STEPS_MOST, 1, 'Steps'), ('seconds', SECONDS_MOST, 30, 'Seconds')):
        if k in b:
            if type(b[k]) is not int: raise ValueError(name + ' must be a whole number.')
            s[k] = min(most, max(low, b[k]))
    if 'ask' in b:
        if b['ask'] not in ('risky', 'every'): raise ValueError('Asking must be risky or every.')
        s['ask'] = b['ask']
    for k in ('keep', 'think', 'glow'):
        if k in b:
            if type(b[k]) is not bool: raise ValueError('This must be on or off.')
            s[k] = b[k]
    if 'blocked' in b:
        names = b['blocked']
        if not isinstance(names, list) or len(names) > 100 or not all(isinstance(n, str) for n in names): raise ValueError('The list of blocked apps is not valid.')
        names = [os.path.basename(n.strip().strip('"').replace('\\', '/')).lower() for n in names if n.strip()]
        names = list(dict.fromkeys(n if n.endswith('.exe') else n + '.exe' for n in names))
        if any(not re.fullmatch(r'[^<>:"/|?*]{1,80}\.exe', n) for n in names): raise ValueError('Give the program name, such as spotify.exe.')
        s['blocked'] = names
    return s


def load(saved):
    """Saved settings at the start of the app. Anything odd means the safe default, so a damaged store never switches this on."""
    SETTINGS.update(DEFAULTS)
    if not isinstance(saved, dict): return
    try: SETTINGS.update(clean({k: v for k, v in saved.items() if k in DEFAULTS and k != 'confirmed'}, {**DEFAULTS, 'confirmed': saved.get('confirmed') is True}))
    except ValueError: pass


def status():
    return {**SETTINGS, 'running': agent.LIVE['running'], 'steps_max': STEPS_MOST, 'seconds_max': SECONDS_MOST, 'always_blocked': sorted(policy.BLOCKED_PROCESSES)}


def setup(): return {**SETTINGS, 'blocked': frozenset(SETTINGS['blocked'])}


def run(job, sid, goal, decide):
    """Returns (text for the main brain, whether the goal was reached). decide(messages, tools) asks the model."""
    if SCREEN[0] is None:
        from .real import Screen
        SCREEN[0] = Screen()
    audit.tidy()
    now = setup()
    if now['mode'] == 'off': return 'Screen control is switched off in Settings.', False
    return agent.run(job, sid, goal, lambda messages: decide(messages, TOOLS[now['mode']]), setup, SCREEN[0])
