import { Loading } from "../components/ui/Loading";

/// Route-level loading state. App Router renders this while a segment is streaming, so a
/// slow API call shows a labelled status instead of an empty frame.
export default function RouteLoading() {
  return (
    <main className="boundary">
      <Loading label="Loading this screen" />
    </main>
  );
}
