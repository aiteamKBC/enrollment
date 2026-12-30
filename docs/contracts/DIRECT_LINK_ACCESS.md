# Contract of Services invitation access

New employer invitations use a private HTTPS link. The bearer secret is placed
in the URL fragment, so it is not sent in the page request or referrer. The
browser removes the fragment immediately and exchanges the secret with the
Contract API for an HttpOnly, Secure, SameSite=Strict session cookie. Successful
agreement requests refresh the one-hour inactivity window. A session expires
eight hours after it originally opened. The exchange and every subsequent read
or write recheck the invitation, recipient, learner, organisation, contract
scope, token generation, expiry and revocation.
Signing still requires the exact issued document, version, artifact hash,
declarations and consent. Provider countersigning and immutable issued and
signed PDF records remain separate.

Resending revokes the previous generation. A used or expired link cannot edit
the draft. Existing OTP-verified sessions and recovery routes remain available
for invitations issued under the earlier workflow; new invitations do not ask
for an OTP. Invitees should use the latest email if their session expires.

**Security model:** possession of the private email link authorises the
recipient-scoped Contract session. It does not independently prove the
recipient's real-world identity. Anyone who obtains the link before it is
revoked or expires may be able to act as the invited representative. Staff
should verify the designated recipient address, use approved delivery
channels, and revoke or resend a link if compromise is suspected. Application
logs and analytics must not record the fragment or exchanged token.

The historical assessment override table is retained for audit. Its Admin
write route and UI have been removed. Contract completion remains tracked
independently of BKSB Initial Assessment access.
