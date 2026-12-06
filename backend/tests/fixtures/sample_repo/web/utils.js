export const formatPrice = (value) => "$" + value.toFixed(2);

export function sumPrices(items) {
  return items.reduce((total, item) => total + item.price, 0);
}
