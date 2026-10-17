export function ContractNotice({ dependency }: { dependency: string }) {
    return <p className="muted" role="status">Backend contract pending: {dependency}. This view will remain empty until the owning service and public gateway route are implemented.</p>;
}