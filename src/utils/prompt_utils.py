"""Prompt filenames and rendering."""

CONDITION_FILES = {
    "p0": "p0_generic.txt",
    "p1": "p1_assessor.txt",
    "p2": "p2_assessor_self_check.txt",
}


def render_prompt(template, answer):
    return (
        template.replace("<<LANGUAGE>>", answer["language"])
        .replace("<<AUTHORITATIVE_CITATION>>", answer["citation"])
        .replace("<<SOURCE_TEXT>>", answer["source_text"])
        .replace("<<ANSWER_TEXT>>", answer["answer_text"])
    )
