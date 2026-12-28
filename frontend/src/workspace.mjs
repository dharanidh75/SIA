export function validCard(card) {
  if (card?.type !== 'study-card.v1' || Object.keys(card).length !== 4)
    return false;
  return ['example', 'question', 'answer'].every(
    (key) =>
      typeof card[key] === 'string' &&
      card[key].trim().length > 0 &&
      card[key].length <= 4000,
  );
}
