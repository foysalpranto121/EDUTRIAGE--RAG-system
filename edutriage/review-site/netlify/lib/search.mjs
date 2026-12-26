// Word search over the textbook passages still in the learner corpus (held-out text is never exported).

const STOP = new Set(
  ("a about all an and any are as at be been but by can could did do does each for from had has have how if in " +
    "into is it its many may more most much no not of on one or other our out over so some such than that the " +
    "their them then there these they this to true under up use used very was way we were what when where " +
    "which while who why will with would you your called").split(" "),
);

const words = (value) => String(value).toLowerCase().match(/[a-z0-9]+/g) ?? [];

/** Light stemming, so "volcanoes" finds "volcano" and "magnets" finds "magnetic". */
const stem = (word) => {
  if (word.length <= 4) return word.length === 4 && word.endsWith("s") && !word.endsWith("ss") ? word.slice(0, -1) : word;
  const cut = word.replace(/(?:ies|es|s|ing|ed)$/, "");
  return cut.length >= 4 ? cut : word;
};

export function searchTerms(query) {
  return [...new Set(words(query).filter((word) => word.length > 1 && !STOP.has(word)).map(stem))].slice(0, 24);
}

/** `passages` are `{ book, lesson, text }`. The result is meant to be cached between searches. */
export function buildIndex(passages) {
  const haystacks = passages.map((passage) => ` ${words(`${passage.lesson} ${passage.text}`).join(" ")} `);
  const lengths = haystacks.map((value) => value.length);
  const mean = lengths.reduce((sum, value) => sum + value, 0) / Math.max(lengths.length, 1);
  return { passages, haystacks, lengths, mean };
}

export function search(index, query, limit = 10) {
  const terms = searchTerms(query);
  const scores = new Float64Array(index.haystacks.length);
  for (const term of terms) {
    const needle = ` ${term}`;
    const counts = [];
    index.haystacks.forEach((haystack, position) => {
      let count = 0;
      for (let at = haystack.indexOf(needle); at >= 0; at = haystack.indexOf(needle, at + needle.length)) count += 1;
      if (count) counts.push([position, count]);
    });
    const rarity = Math.log(1 + (index.haystacks.length - counts.length + 0.5) / (counts.length + 0.5));
    for (const [position, count] of counts) {
      const length = 0.25 + 0.75 * (index.lengths[position] / index.mean);
      scores[position] += (rarity * count * 2.2) / (count + 1.2 * length);
    }
  }
  const results = [...scores.keys()]
    .filter((position) => scores[position] > 0)
    .sort((a, b) => scores[b] - scores[a] || a - b)
    .slice(0, limit)
    .map((position) => index.passages[position]);
  return { terms, results };
}
