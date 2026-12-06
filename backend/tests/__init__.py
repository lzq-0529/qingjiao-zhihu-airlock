import os

os.environ["SZZZ_LEXICON_PATH"] = ":memory:"
os.environ["SZZZ_LEXICON_ISOLATE"] = "1"
# The product always runs the ELECTRA model; most rule tests are written against RaNER-shaped
# model output, so the suite pins RaNER. Tests of the ELECTRA default clear this variable.
os.environ.setdefault("SZZZ_NER_BACKEND", "raner")
