from edutriage_core.retrieval.tokenize import stem
from edutriage_core.verification.lexical import LexicalVerifier, _get_content_words

# Test case
verifier = LexicalVerifier()
answer = 'Plants use photosynthesis in chloroplasts.'
in_scope = {'plant', 'photosynthesi', 'chloroplast'}
result = verifier.scope_check(answer, in_scope, glossary=set())
print(result)
