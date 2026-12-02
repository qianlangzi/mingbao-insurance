import { useState, type FormEvent } from 'react';
import { Alert, Button, Input } from 'antd';
import { download, request } from './api';

interface AuditEvent {
  id: string;
  actor_id: string;
  actor_role: string;
  action: string;
  outcome: string;
  occurred_at: string;
  request_id: string;
  evidence: Record<string, unknown>;
}

const PAGE_SIZE = 100;
const applicationId = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;

export function AuditWorkspace({ onLogout }: { onLogout: () => void }) {
  const [id, setId] = useState('');
  const [loadedId, setLoadedId] = useState('');
  const [items, setItems] = useState<AuditEvent[]>([]);
  const [offset, setOffset] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  function path(caseId: string, start: number) {
    return `/audit/cases/${caseId}/events?limit=${PAGE_SIZE}&offset=${start}`;
  }

  async function search(caseId: string, start = 0) {
    setError('');
    setBusy(true);
    try {
      const result = await request<{ items: AuditEvent[] }>(path(caseId, start));
      setLoadedId(caseId);
      setItems(result.items);
      setOffset(start);
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!busy && applicationId.test(id.trim())) void search(id.trim());
  }

  return (
    <main className="audit-workspace">
      <header className="inline spread">
        <h1>明保业务审计</h1>
        <Button onClick={onLogout}>退出登录</Button>
      </header>
      <form onSubmit={submit}>
        <label htmlFor="audit-case">投保申请编号</label>
        <div className="inline">
          <Input id="audit-case" value={id} onChange={event => setId(event.target.value)} />
          <Button type="primary" htmlType="submit" loading={busy} disabled={!applicationId.test(id.trim())}>查询</Button>
        </div>
      </form>
      {error && <Alert type="error" message={error} showIcon />}
      {loadedId && (
        <>
          <p className="mono">{loadedId}</p>
          {items.length === 0 && <p>当前页没有审计记录。</p>}
          <div className="inline">
            <Button disabled={busy || offset === 0} onClick={() => void search(loadedId, offset - PAGE_SIZE)}>上一页</Button>
            <Button disabled={busy || items.length < PAGE_SIZE} onClick={() => void search(loadedId, offset + PAGE_SIZE)}>下一页</Button>
            <Button
              disabled={busy || items.length === 0}
              onClick={() => void download(`${path(loadedId, offset)}&export=true`, `${loadedId}-audit.json`).catch(error => setError(error.message))}
            >
              导出本页
            </Button>
          </div>
          <ol className="audit-events">
            {items.map(item => (
              <li key={item.id}>
                <strong>{item.action}</strong>
                <div>{new Date(item.occurred_at).toLocaleString('zh-CN')} · {item.actor_role} / {item.actor_id} · {item.outcome}</div>
                <details>
                  <summary>依据与请求编号</summary>
                  <div className="mono">{item.request_id}</div>
                  <pre>{JSON.stringify(item.evidence, null, 2)}</pre>
                </details>
              </li>
            ))}
          </ol>
        </>
      )}
    </main>
  );
}
