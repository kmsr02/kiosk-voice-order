export class AppError extends Error {
  constructor(status, code, message) { super(message); this.status = status; this.code = code; }
}
export function requireValue(condition, code, message, status = 400) {
  if (!condition) throw new AppError(status, code, message);
}
