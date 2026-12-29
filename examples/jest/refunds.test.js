const { RefundError, refund } = require("./refunds.js");

describe("refund", () => {
  test("needs approval", () => {
    expect(() => refund(500, 1000, false)).toThrow(RefundError);
  });

  test("cannot exceed the payment", () => {
    expect(() => refund(1500, 1000, true)).toThrow(RefundError);
  });
});
