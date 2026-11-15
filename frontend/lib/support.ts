/// The store listings require a monitored support address, and it must not be a
/// placeholder baked into a page. The operator sets SUPPORT_EMAIL on the deployment;
/// when it is absent the page says so instead of publishing a dead mailbox.
export function supportEmail(): string | null {
  const candidate =
    process.env.SUPPORT_EMAIL?.trim() ||
    process.env.NEXT_PUBLIC_SUPPORT_EMAIL?.trim() ||
    "";
  return /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(candidate) ? candidate : null;
}
