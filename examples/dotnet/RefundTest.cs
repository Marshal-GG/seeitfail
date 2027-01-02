using System;
using Xunit;

namespace Refunds.Tests;

public class RefundTest
{
    [Fact]
    public void NeedsApproval()
    {
        Assert.Throws<InvalidOperationException>(() => Refund.Issue(500, paid: 1000, approved: false));
    }

    [Fact]
    public void CannotExceedPayment()
    {
        Assert.Throws<ArgumentOutOfRangeException>(() => Refund.Issue(1500, paid: 1000, approved: true));
    }

    [Fact]
    public void ReturnsTheAmount()
    {
        Assert.Equal(500, Refund.Issue(500, paid: 1000, approved: true));
    }
}
