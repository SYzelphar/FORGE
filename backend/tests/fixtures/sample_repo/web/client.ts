import { formatPrice } from "./utils";

export interface CartItem {
  name: string;
  price: number;
}

export async function fetchCart(owner: string): Promise<CartItem[]> {
  const response = await fetch(`/api/cart/${owner}`);
  return response.json();
}

export class CartView {
  constructor(private items: CartItem[]) {}

  render(): string {
    return this.items.map((item) => `${item.name}: ${formatPrice(item.price)}`).join("\n");
  }
}
