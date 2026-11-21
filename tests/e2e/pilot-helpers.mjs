export async function isCompletedOperation(response, kind) {
  if (!response.url().includes('/api/v1/pilot/') || !response.ok()) return false;
  if (!/\/operations(?:\/[^/?]+)?(?:\?|$)/.test(response.url())) return false;
  try {
    const body = await response.json();
    return body.status === 'completed' && body.kind === kind;
  } catch { return false; }
}
