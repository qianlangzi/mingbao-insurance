import { useEffect, useState } from 'react';
import { Alert, Drawer, Empty, Input, Segmented, Spin, Tag } from 'antd';
import { post, request } from './api';
import { MarkdownMessage } from './MarkdownMessage';
import type { Source } from './types';

interface Answer { answer: string; answer_mode: string; sources: Source[]; retrieval: { latency_ms: number } }
interface Status { entries: number; sources: number; generation: string }

export function KnowledgeDrawer({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [query, setQuery] = useState('');
  const [mode, setMode] = useState('查原文');
  const [items, setItems] = useState<Source[]>([]);
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [status, setStatus] = useState<Status | null>(null);
  const [busy, setBusy] = useState(false);
  const [searched, setSearched] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    request<Status>('/knowledge/status').then(value => { if (!cancelled) setStatus(value); })
      .catch(reason => { if (!cancelled) setError((reason as Error).message); });
    return () => { cancelled = true; };
  }, [open]);

  async function search(value: string) {
    if (!value.trim() || busy) return;
    setBusy(true); setError(''); setAnswer(null); setItems([]); setSearched(false);
    try {
      if (mode === '查原文') {
        const result = await request<{ items: Source[] }>(`/knowledge?q=${encodeURIComponent(value.trim())}`);
        setItems(result.items);
      } else {
        const result = await post<Answer>('/knowledge/answer', { question: value.trim() });
        setAnswer(result); setItems(result.sources);
      }
      setSearched(true);
    } catch (reason) { setError((reason as Error).message); }
    finally { setBusy(false); }
  }

  return <Drawer title="出单知识库" width={600} open={open} onClose={onClose}>
    <p className="muted">{status ? `${status.sources} 份资料 · ${status.entries} 条知识` : '正在读取知识库'}。支持换一种说法提问，每条依据可定位到原文件。</p>
    <Segmented options={['查原文', '问知识库']} value={mode} disabled={busy} onChange={value => { setMode(value); setSearched(false); setItems([]); setAnswer(null); }} />
    <div style={{ margin: '16px 0' }}><Input.Search aria-label="搜索知识库" value={query} onChange={event => setQuery(event.target.value)}
      placeholder="例如：车子还在还贷款，需要提供什么？" enterButton={mode === '查原文' ? '检索' : '提问'} loading={busy} onSearch={search} /></div>
    {error && <Alert type="error" showIcon message={error} />}
    {busy && <p><Spin size="small" /> 正在查找依据{mode === '问知识库' ? '并组织回答' : ''}…</p>}
    {answer && <section aria-label="知识库回答"><Tag>{answer.answer_mode === 'llm' ? '依据原文生成' : answer.answer_mode === 'abstained' ? '依据不足' : '原文摘录'}</Tag><MarkdownMessage content={answer.answer} /></section>}
    {searched && !items.length && !answer && <Empty description="未找到足够相关的条目，请补充问题中的车辆或业务场景" />}
    {items.map(source => <article className="knowledge-result" key={source.chunk_id || source.id}>
      <Tag>{source.sheet} · 第{source.row}行</Tag><Tag>{source.reviewed ? '已审核' : '待业务审核'}</Tag>
      <p>{source.text}</p><small>{source.file}{source.revision_id && ` · 版本 ${source.revision_id.slice(0, 8)}`}</small>
    </article>)}
  </Drawer>;
}
