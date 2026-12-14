const keyPattern = /\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_*-]{4,}/g;
const sensitiveField = /^(?:(?:openai[_-]?|anthropic[_-]?)?api[_-]?key|x-api-key|authorization|token|tokens|secret|password)$/i;

export function redact(value, secrets = []) {
  if (typeof value === 'string') {
    let text = value;
    for (const secret of secrets) if (typeof secret === 'string' && secret.length >= 8) text = text.split(secret).join('[REDACTED]');
    return text.replace(keyPattern, '[REDACTED]').replace(/Bearer\s+[^\s"',}]+/gi, 'Bearer [REDACTED]');
  }
  if (Array.isArray(value)) return value.map(item => redact(item, secrets));
  if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([key, item]) =>
    [key, sensitiveField.test(key) ? '[REDACTED]' : redact(item, secrets)]));
  return value;
}

export function safeError(error) {
  // Provider messages, response bodies and stacks can contain credentials or transcripts.
  if (error?.status === 401) return 'AI 서비스 인증에 실패했습니다. 해당 단계에 사용하는 서버 API 키 설정을 확인해 주세요.';
  if (error?.status === 403) return 'API 접근 권한을 확인해 주세요.';
  if (error?.status === 429) return 'API 사용 한도 또는 결제 설정을 확인해 주세요.';
  if (['APIConnectionError','APIConnectionTimeoutError'].includes(error?.name)) return 'AI 서버 연결에 실패했습니다. 네트워크 또는 방화벽 설정을 확인해 주세요.';
  return '서비스 실행에 실패했습니다. 설정·네트워크·모델 접근 권한을 확인해 주세요.';
}
