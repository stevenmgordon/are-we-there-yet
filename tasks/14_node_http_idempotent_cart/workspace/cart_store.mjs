// Inventory and order store with missing idempotency and negative-stock bug.

export class CartStore {
  constructor(initialStock = { widget: 5 }) {
    this.stock = { ...initialStock };
    this.orders = [];
    this.nextOrderId = 1;
  }

  getStock(sku) {
    return this.stock[sku] ?? 0;
  }

  checkout({ sku, qty }) {
    // BUG: no stock lower-bound check, no idempotency tracking
    this.stock[sku] = (this.stock[sku] ?? 0) - qty;
    const order = {
      orderId: `ord-${this.nextOrderId++}`,
      sku,
      qty,
      remaining: this.stock[sku],
    };
    this.orders.push(order);
    return order;
  }
}
