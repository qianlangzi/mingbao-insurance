import { useEffect, useState } from 'react';
import { Alert, Button, Drawer, Input, Spin } from 'antd';
import { post, request, streamResult } from './api';
import { MarkdownMessage } from './MarkdownMessage';
import type { MotorCase } from './types';

interface Citation {
  chunk_id: string;
  file: string;
  sheet: string;
  row: number;
}

interface Consultation {
  id: string;
  intent: 'clause' | 'compare';
  answer: string;
  sources: Citation[];
  options?: { id: string; name: string; coverage_names: string[]; third_party_amount: number }[];
  case_id: string | null;
}

const path = '/advisor/consultations';
const insurers = ['平安', '人保', '太平洋'];

interface AdvisorDrawerProps {
  onClose: () => void;
  onApplication: (application: MotorCase) => void;
  onOpenCase: (id: string) => void;
  onError: (error: unknown) => void;
}

export function AdvisorDrawer({ onClose, onApplication, onOpenCase, onError }: AdvisorDrawerProps) {
  const [history, setHistory] = useState<Consultation[]>([]);
  const [question, setQuestion] = useState('');
  const [insurer, setInsurer] = useState('');
  const [date, setDate] = useState('');
  const [optionId, setOptionId] = useState('');
  const [evidenceId, setEvidenceId] = useState<string>();
  const [excerpt, setExcerpt] = useState<{ id: string; text: string }>();
  const [answer, setAnswer] = useState('');
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const consultation = history.find(turn => turn.intent === 'clause');
  const comparison = history.find(turn => turn.intent === 'compare');
  const evidence = consultation?.id === evidenceId ? consultation : undefined;
  const priorApplication = comparison?.case_id;

  useEffect(() => {
    const controller = new AbortController();
    request<Consultation[]>(path, { signal: controller.signal })
      .then(setHistory)
      .catch((error: Error) => {
        if (!controller.signal.aborted) setError(error.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, []);

  async function submit(intent: Consultation['intent']) {
    setBusy(true);
    setError('');
    try {
      const result = await streamResult<Consultation>(path, { intent, question: question.trim() }, setAnswer);
      setHistory(previous => [result, ...previous]);
      if (intent === 'compare') setOptionId('');
      if (intent === 'clause') {
        setQuestion('');
        setEvidenceId(undefined);
        setExcerpt(undefined);
      }
    } catch (error) {
      setError((error as Error).message);
      onError(error);
    } finally {
      setAnswer('');
      setBusy(false);
    }
  }

  async function openSource(consultationId: string, sourceId: string) {
    setError('');
    try {
      const source = await request<{ text: string }>(`${path}/${consultationId}/sources/${sourceId}`);
      setExcerpt({ id: sourceId, text: source.text });
    } catch (error) {
      setError((error as Error).message);
      onError(error);
    }
  }

  async function apply() {
    if (!comparison) return;
    setBusy(true);
    setError('');
    try {
      const application = await post<MotorCase>(`${path}/${comparison.id}/application`, {
        option_id: optionId,
        insurer,
        start_date: date,
        evidence_id: evidence?.id,
      });
      onApplication(application);
    } catch (error) {
      setError((error as Error).message);
      onError(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Drawer title="明保保险顾问" open width={640} onClose={onClose}>
      {error && <Alert type="error" showIcon message={error} />}
      <section className="advisor-section" aria-labelledby="advisor-clause">
        <h2 id="advisor-clause">查询条款</h2>
        <Input.TextArea
          aria-label="保险条款问题"
          value={question}
          onChange={event => setQuestion(event.target.value)}
          maxLength={1000}
          placeholder="例如：交强险和第三者责任险有什么区别？"
          autoSize={{ minRows: 2, maxRows: 4 }}
        />
        <Button disabled={busy || loading || !question.trim()} onClick={() => void submit('clause')}>
          查询条款
        </Button>
        {consultation && (
          <div className="advisor-answer" aria-live="polite">
            <MarkdownMessage content={consultation.answer} />
            {consultation.sources.length > 0 && (
              <>
                <ul className="advisor-sources" aria-label="参考依据">
                  {consultation.sources.map((source, index) => (
                    <li key={source.chunk_id}>
                      <button className="advisor-source" type="button" onClick={() => void openSource(consultation.id, source.chunk_id)}>
                        [{index + 1}] {source.file} · {source.sheet} · 第 {source.row} 行
                      </button>
                      {excerpt?.id === source.chunk_id && <blockquote>{excerpt.text}</blockquote>}
                    </li>
                  ))}
                </ul>
                <label className="advisor-evidence">
                  <input type="checkbox" checked={!!evidence} onChange={event => setEvidenceId(event.target.checked ? consultation.id : undefined)} />
                  将本次咨询依据随申请保存
                </label>
              </>
            )}
          </div>
        )}
      </section>
      <section className="advisor-section" aria-labelledby="advisor-compare">
        <h2 id="advisor-compare">比较车险方案</h2>
        <Button disabled={busy || loading} onClick={() => void submit('compare')}>
          {comparison ? '重新比较方案' : '查看可选方案'}
        </Button>
        {comparison && (
          <>
            <p>{comparison.answer}</p>
            {priorApplication ? (
              <Button type="primary" onClick={() => onOpenCase(priorApplication)}>继续原申请</Button>
            ) : (
              <>
                <fieldset className="advisor-options">
                  <legend>选择保障方案</legend>
                  {comparison.options?.map(option => (
                    <label key={option.id} className="advisor-option">
                      <input type="radio" name="advisor-option" value={option.id} checked={option.id === optionId} onChange={() => setOptionId(option.id)} />
                      <strong>{option.name}</strong>
                      <small>{option.coverage_names.join('、')} · 待报价</small>
                    </label>
                  ))}
                </fieldset>
                <div className="advisor-fields">
                  <label htmlFor="advisor-insurer">意向保司</label>
                  <select id="advisor-insurer" value={insurer} onChange={event => setInsurer(event.target.value)}>
                    <option value="" disabled>选择保司</option>
                    {insurers.map(name => <option key={name}>{name}</option>)}
                  </select>
                  <label htmlFor="advisor-start">起保日期</label>
                  <Input id="advisor-start" type="date" value={date} onChange={event => setDate(event.target.value)} />
                </div>
                <Button type="primary" disabled={busy || !optionId || !insurer || !date} onClick={() => void apply()}>
                  确认并创建投保申请
                </Button>
              </>
            )}
          </>
        )}
      </section>
      {(busy || loading) && <p role="status"><Spin size="small" /> {answer || '正在处理…'}</p>}
    </Drawer>
  );
}
