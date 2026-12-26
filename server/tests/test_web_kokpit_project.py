"""Project mode in the interface: what an address asks for, and the questions of the ideas helper."""
from __future__ import annotations

from test_web_logic import WEB, _run_ts

RULES = WEB / "features" / "kokpit" / "projectRules.ts"


def test_the_address_says_which_project_is_open(tmp_path):
    out = _run_ts(tmp_path, RULES, """
const at = (url, on, type = 'PUSH', state = null) => { const [pathname, q = ''] = url.split('?'); return m.modeAt({ pathname, search: q && '?' + q, state }, type, on) }
return {
  page: at('/project/monos', false), picker: at('/project', false),
  other: at('/sessions?path=projects/jeu/topics/main&session=x', true),
  loose: at('/sessions?path=agents/x&session=x', true),
  agent: at('/agents/jeu/main/veille', true),
  tidied: at('/sessions?path=projects/jeu/topics/main&session=x', true, 'REPLACE'),
  normal: at('/sessions?path=projects/jeu/topics/main&session=x', false),
  unified: at('/chat?path=projects/jeu/topics/main&new=1', true), chat: at('/chat', true), asked: at('/chat', false, 'PUSH', { project: 'jeu' }), leave: at('/', true, 'PUSH', { project: null }),
}""")
    on = lambda p: {"on": True, "active": p}
    assert out == {"page": on("monos"), "picker": on(""), "other": on("jeu"), "loose": {"on": False, "active": ""},
                   "agent": on("jeu"), "tidied": None, "normal": None, "unified": on("jeu"), "chat": None, "asked": on("jeu"),
                   "leave": {"on": False, "active": ""}}


def test_the_questions_of_a_message_are_cut_out_and_an_unreadable_one_stays_text(tmp_path):
    out = _run_ts(tmp_path, RULES, r"""
const block = (s) => '```kokpit-question\n' + s + '\n```'
return [m.questionsIn('Avant\n\n' + block('{"question":"Quoi ?","options":["a"],"why":"x"}')), m.questionsIn(block('{pas du json')), m.questionsIn('rien')]""")
    assert out[0] == ["Avant\n\n", {"question": "Quoi ?", "options": ["a"], "why": "x"}]
    assert out[1] == ["```kokpit-question\n{pas du json\n```"]
    assert out[2] == ["rien"]
