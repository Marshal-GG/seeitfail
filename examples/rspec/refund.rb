class RefundError < StandardError; end

def refund(amount, paid, approved:)
  raise RefundError, "needs approval" unless approved
  raise RefundError, "more than was paid" if amount > paid

  amount
end
