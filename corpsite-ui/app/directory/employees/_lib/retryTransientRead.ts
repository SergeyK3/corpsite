/** Retry idempotent reads while the TEST upstream restarts during a release switch. */
export async function retryTransientRead<T>(read: () => Promise<T>): Promise<T> {
  const delays = [300, 700, 1500, 3000, 6000, 6000];
  for (let attempt = 0; ; attempt += 1) {
    try {
      return await read();
    } catch (cause) {
      const status = typeof cause === "object" && cause !== null && "status" in cause
        ? Number((cause as { status?: unknown }).status) : NaN;
      const message = cause instanceof Error ? cause.message : "";
      const transient = [502, 503, 504].includes(status)
        || /\b(?:HTTP\s*)?(?:502|503|504)\b/.test(message)
        || cause instanceof TypeError;
      if (!transient || attempt >= delays.length) throw cause;
      await new Promise((resolve) => setTimeout(resolve, delays[attempt]));
    }
  }
}
