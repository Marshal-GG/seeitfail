require_relative "../refund"

RSpec.describe "refund" do
  it "needs approval" do
    expect { refund(50, 100, approved: false) }.to raise_error(RefundError, "needs approval")
  end

  it "cannot exceed the payment" do
    expect { refund(101, 100, approved: true) }.to raise_error(RefundError, "more than was paid")
  end

  it "returns an approved refund up to the amount paid" do
    expect(refund(100, 100, approved: true)).to eq(100)
  end
end
