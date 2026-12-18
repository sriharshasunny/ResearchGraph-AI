export type AsyncGuard = { current: boolean };

/** Runs one confirmation at a time and reports success only after the operation resolves. */
export async function performConfirmedAction(
  guard: AsyncGuard,
  operation: () => void | Promise<void>,
  onFailure: (error: unknown) => void,
): Promise<boolean> {
  if (guard.current) return false;
  guard.current = true;
  try {
    await operation();
    return true;
  } catch (error) {
    onFailure(error);
    return false;
  } finally {
    guard.current = false;
  }
}
