#[derive(Debug, PartialEq, Eq)]
pub enum RefundError {
    NotApproved,
    TooMuch,
}

/// Return the approved refund amount in cents.
pub fn refund(amount: u64, paid: u64, approved: bool) -> Result<u64, RefundError> {
    if !approved {
        return Err(RefundError::NotApproved);
    }
    if amount > paid {
        return Err(RefundError::TooMuch);
    }
    Ok(amount)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn refund_needs_approval() {
        assert_eq!(refund(500, 1000, false), Err(RefundError::NotApproved));
    }

    #[test]
    fn refund_capped_at_payment() {
        assert_eq!(refund(1500, 1000, true), Err(RefundError::TooMuch));
    }

    #[test]
    fn approved_full_refund() {
        assert_eq!(refund(1000, 1000, true), Ok(1000));
    }
}
