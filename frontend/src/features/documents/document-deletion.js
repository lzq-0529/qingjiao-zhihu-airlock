export async function runOptimisticDocumentDelete({
  removeImmediately,
  requestDelete,
  restoreOnFailure,
}) {
  removeImmediately();
  try {
    return await requestDelete();
  } catch (error) {
    restoreOnFailure(error);
    throw error;
  }
}
