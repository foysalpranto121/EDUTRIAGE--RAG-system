from edutriage_core.verification.lexical import _get_content_words
from edutriage_core.retrieval.tokenize import stem

answer = 'Plants use photosynthesis in chloroplasts.'
content = _get_content_words(answer)
print('content:', content)

in_scope = {'plant', 'photosynthesi', 'chloroplast'}
vocab_stemmed = set()
for v in in_scope:
    vocab_stemmed.add(stem(v.lower()))
    vocab_stemmed.add(v.lower())
print('vocab_stemmed:', vocab_stemmed)

for word in content:
    in_s = word in vocab_stemmed
    for v in in_scope:
        if stem(v.lower()) == word:
            in_s = True
    print(f'{word}: in_scope={in_s}')
