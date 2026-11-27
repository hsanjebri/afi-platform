export function Notice({ title, body }: { title: string; body: string }) {
  return (
    <main className="notice">
      <h1>{title}</h1>
      <p>{body}</p>
    </main>
  );
}
