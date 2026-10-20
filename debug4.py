from edutriage_core.verification.lexical import LexicalVerifier
verifier = LexicalVerifier()
answer = 'Plants use photosynthesis in chloroplasts.'
in_scope = {'plant', 'photosynthesi', 'chloroplast'}
glossary = set()
result = verifier.scope_check(answer, in_scope, glossary)
# The test expects osr == 0 - meaning nothing is out of scope
# But 'photosynthesis' (content word) and 'use' are out of scope
# 'photosynthesis' doesn't match 'photosynthesi' in our current logic
