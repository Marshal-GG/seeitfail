using System;

namespace Refunds;

public static class Refund
{
    // Amounts are in cents.
    public static int Issue(int amount, int paid, bool approved)
    {
        if (!approved)
            throw new InvalidOperationException("needs approval");
        if (amount > paid)
            throw new ArgumentOutOfRangeException(nameof(amount), "more than was paid");
        return amount;
    }
}
