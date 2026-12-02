import { useEffect, useRef, useState } from 'react';
import { Alert, App as AntApp, Button, Checkbox, Drawer, Empty, Input, InputNumber, Modal, Select, Spin, Tag } from 'antd';
import { ArrowRightOutlined, CarOutlined, CheckCircleOutlined, CustomerServiceOutlined, FileSearchOutlined, LogoutOutlined, PlusOutlined, SafetyCertificateOutlined, SearchOutlined, SendOutlined, TeamOutlined } from '@ant-design/icons';
import { ApiError, post, readSession, request, saveSession, streamChat } from './api';
import { AdvisorDrawer } from './AdvisorDrawer';
import { AuditWorkspace } from './AuditWorkspace';
import { MarkdownMessage } from './MarkdownMessage';
import { CreateVehicleModal } from './CreateVehicleModal';
import { KnowledgeDrawer } from './KnowledgeDrawer';
import { QuoteItems, WorkflowPanel } from './WorkflowPanel';
import { isDemo } from './config';
import { COVERAGES, STAGES, money, type CaseSummary, type MotorCase, type Plan, type Session, type Source } from './types';

function Brand({ light = false }: { light?: boolean }) { return <div className={`brand ${light ? 'light' : ''}`}><span className="brand-icon"><SafetyCertificateOutlined /></span><div><strong>明保</strong><span>保险顾问与投保平台</span></div></div>; }

export default function App() {
  const [session, setSession] = useState<Session | null>(readSession);
  const checkout = new URLSearchParams(location.search).get('checkout');
  function login(value: Session) { saveSession(value); setSession(value); }
  function logout() { void post('/auth/logout').catch(() => undefined); saveSession(null); setSession(null); }
  if (!session) return <Login onLogin={login} />;
  if (session.user.role === 'auditor') return <AuditWorkspace onLogout={logout} />;
  if (checkout) return <Checkout caseId={checkout} onLogout={logout} />;
  return <Workspace key={session.token} session={session} onLogout={logout} />;
}

function Login({ onLogin }: { onLogin: (session: Session) => void }) {
  const [tokenLogin, setTokenLogin] = useState(false);
  const demo = isDemo() && !tokenLogin;
  const [role, setRole] = useState('customer'), [salesperson, setSalesperson] = useState(new URLSearchParams(location.search).get('salesperson_id') || 'S001');
  const [accessToken, setAccessToken] = useState('');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  async function submit() {
    setBusy(true); setError('');
    try {
      onLogin(demo
        ? await post<Session>('/auth/demo', { role, salesperson_id: salesperson })
        : await post<Session>('/auth/token', { token: accessToken }));
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  return <main className="login-shell"><section className="login-story"><Brand light /><div className="login-heading"><span className="eyebrow">从一份资料，到一份安心</span><h1>车险办理，<br />一步一步<br /><em>心中有数。</em></h1><p>与你一起核对信息、挑选保障、跟进核保。<br />让每辆车，都拥有清晰的投保进度。</p></div><div className="route-art" aria-hidden="true"><span className="route-start" /><span className="route-line" /><span className="route-car"><CarOutlined /></span><span className="route-end"><CheckCircleOutlined /></span><div className="route-label">资料 → 方案 → 报价 → 保单</div></div><footer>明保 · MOTOR INSURANCE ASSISTANT</footer></section>
    <section className="login-form">
      {demo ? <Tag className="demo-tag">本地演示工作台</Tag> : <Tag className="demo-tag" color="green">正式接入模式</Tag>}
      <h2>开始办理你的车险</h2>
      {demo ? <>
        <p className="muted">选择身份，带上你的业务员编号。</p>
        <div className="role-picker"><button className={role === 'customer' ? 'selected' : ''} onClick={() => setRole('customer')}><CarOutlined /><strong>我是客户</strong><span>办理与查看我的车辆</span></button><button className={role === 'salesperson' ? 'selected' : ''} onClick={() => setRole('salesperson')}><TeamOutlined /><strong>我是业务员</strong><span>批量办理与人工协助</span></button></div>
        <label className="field-label" htmlFor="salesperson">归属业务员编号</label>
        <Input id="salesperson" size="large" value={salesperson} onChange={e => setSalesperson(e.target.value)} placeholder="S001" />
        <p className="caption">客户与业务员使用同一编号，即可共享办理进度。</p>
      </> : <>
        <p className="muted">使用服务端签发的访问令牌登录。</p>
        <label className="field-label" htmlFor="access-token">访问令牌</label>
        <Input.Password id="access-token" size="large" value={accessToken} onChange={e => setAccessToken(e.target.value)} placeholder="由管理员在服务端配置" />
        <p className="caption">令牌只用于换取会话，不会写入地址栏或后续请求。</p>
      </>}
      <div className="insurance-types"><div className="active"><CarOutlined /> 车险 <CheckCircleOutlined /></div><div>财险 <small>筹备中</small></div><div>人寿险 <small>筹备中</small></div></div>
      {error && <Alert type="error" showIcon message={error} />}
      <Button block type="primary" size="large" loading={busy} disabled={busy || (!demo && !accessToken.trim())} icon={<ArrowRightOutlined />} iconPosition="end" onClick={() => void submit()}>进入车险工作台</Button>
      {isDemo() && (
        <Button type="link" onClick={() => { setTokenLogin(!tokenLogin); setError(''); setAccessToken(''); }}>
          {tokenLogin ? '返回演示登录' : '使用访问令牌登录'}
        </Button>
      )}
      <p className="login-note">{demo ? <>演示环境使用样例 OCR、测试报价与模拟支付，<br />可完整体验流程，无需提交真实证件或付款。</> : <>业务能力由已配置的外部网关提供；未接入的能力会明确报错，不返回演示数据。</>}</p>
    </section></main>;
}

function Workspace({ session, onLogout }: { session: Session; onLogout: () => void }) {
  const { message } = AntApp.useApp();
  const [cases, setCases] = useState<CaseSummary[]>([]), [current, setCurrent] = useState<MotorCase | null>(null);
  const [loading, setLoading] = useState(true), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [text, setText] = useState(''), [search, setSearch] = useState(''), [streamText, setStreamText] = useState('');
  const [createOpen, setCreateOpen] = useState(false);
  const [advisorOpen, setAdvisorOpen] = useState(false);
  const [knowledgeOpen, setKnowledgeOpen] = useState(false);
  const [source, setSource] = useState<Source | null>(null), [batchOpen, setBatchOpen] = useState(false), [historyOpen, setHistoryOpen] = useState(false);
  const messageList = useRef<HTMLDivElement>(null);
  useEffect(() => { if (messageList.current) messageList.current.scrollTop = messageList.current.scrollHeight; }, [current?.id, current?.messages.length, streamText]);
  const sequence = useRef(0), currentRef = useRef<MotorCase | null>(null), busyRef = useRef(false);
  currentRef.current = current; busyRef.current = busy;
  async function refresh() { const rows = await request<CaseSummary[]>('/cases'); setCases(rows); return rows; }
  function fail(e: unknown) { if (e instanceof ApiError && e.status === 401) { onLogout(); return; } setError((e as Error).message); }
  async function select(id: string) {
    const seq = ++sequence.current; setLoading(true); setError('');
    try { const c = await request<MotorCase>(`/cases/${id}`); if (seq === sequence.current) { setCurrent(c); setText(''); } } catch (e) { fail(e); } finally { if (seq === sequence.current) setLoading(false); }
  }
  useEffect(() => {
    let cancelled = false;
    (async () => { try { await request('/auth/me'); const rows = await refresh(); if (!cancelled && rows.length) await select(rows[0].id); } catch (e) { if (!cancelled) fail(e); } finally { if (!cancelled) setLoading(false); } })();
    function onFocus() { if (busyRef.current) return; void refresh().then(async () => { const c = currentRef.current; if (c) { const result = await request<MotorCase>(`/cases/${c.id}`); if (currentRef.current?.id === result.id) setCurrent(result); } }).catch(fail); }
    window.addEventListener('focus', onFocus);
    return () => { cancelled = true; window.removeEventListener('focus', onFocus); };
  }, []);
  async function run(work: () => Promise<MotorCase>, success?: string) {
    if (busyRef.current) return; busyRef.current = true; setBusy(true); setError('');
    try { const result = await work(); setCurrent(result); await refresh(); if (success) void message.success(success); } catch (e) { fail(e); } finally { busyRef.current = false; setBusy(false); }
  }
  async function send(value = text) {
    if (!current || !value.trim() || busy) return;
    setBusy(true); busyRef.current = true; setError(''); setStreamText('');
    try { const result = await streamChat(current.id, value.trim(), setStreamText); setCurrent(result.case); setText(''); await refresh(); } catch (e) { fail(e); } finally { setBusy(false); busyRef.current = false; setStreamText(''); }
  }
  const filtered = cases.filter(c => c.title.toLowerCase().includes(search.toLowerCase()));
  const stageIndex = current ? ['collect', 'recommend', 'identity', 'review', 'inspection', 'payment', 'issued'].indexOf(current.stage === 'human' ? current.handoff?.resume_stage || 'collect' : current.stage) : 0;
  const quote = current?.quote || current?.estimate;
  return <div className="workspace"><aside className="sidebar"><Brand /><div className="workspace-label">车辆工作台 <span>{session.user.role === 'salesperson' ? '业务员' : '客户'}</span></div><Button aria-label="新建车辆会话" title="新建车辆会话" block type="primary" icon={<PlusOutlined />} disabled={busy} onClick={() => setCreateOpen(true)}>新建车辆会话</Button><Input className="search-input" aria-label="搜索车牌" prefix={<SearchOutlined />} placeholder="搜索车牌 / 车架号" value={search} onChange={e => setSearch(e.target.value)} /><div className="list-caption">我的车辆 <span>{cases.length}</span></div><nav className="case-list">{filtered.map(c => <button aria-label={`${c.title} ${STAGES[c.stage]}`} title={c.title} disabled={busy} className={`case-item ${current?.id === c.id ? 'active' : ''}`} key={c.id} onClick={() => select(c.id)}><div className="case-icon"><CarOutlined /></div><div><strong>{c.title}</strong><span><i className={`status-dot ${c.stage}`} />{STAGES[c.stage]}</span></div>{c.stage === 'issued' && <CheckCircleOutlined className="case-done" />}</button>)}{!filtered.length && <p className="sidebar-empty">还没有车辆会话<br />从上方新建开始</p>}</nav>
      <div className="sidebar-tools"><Button aria-label="出单知识库" title="出单知识库" icon={<FileSearchOutlined />} onClick={() => setKnowledgeOpen(true)}>出单知识库</Button>{session.user.role === 'salesperson' && <Button aria-label="批量办理" title="批量办理" icon={<TeamOutlined />} disabled={busy} onClick={() => setBatchOpen(true)}>批量办理</Button>}</div><div className="user-box"><span className="user-avatar">{session.user.role === 'salesperson' ? '业' : '客'}</span><div><strong>{session.user.name}</strong><small>业务员 {session.user.salesperson_id}</small></div><Button type="text" aria-label="退出登录" icon={<LogoutOutlined />} onClick={onLogout} /></div>
    </aside><div className="main-area"><header className="topbar"><div><span className="breadcrumb">车险 / 车辆会话</span><h1>{current?.title || '车险办理工作台'}{current && <Tag>{STAGES[current.stage]}</Tag>}</h1></div><div className="top-actions">{isDemo() && <span className="demo-indicator"><i /> 演示环境</span>}{current && <Button aria-label="转人工" icon={<CustomerServiceOutlined />} disabled={busy || current.stage === 'human'} onClick={() => run(() => post(`/cases/${current.id}/actions`, { action: 'handoff', reason: '用户请求人工协助' }))}>转人工</Button>}</div></header>
      <div className="advisor-entry">
        <Button icon={<FileSearchOutlined aria-hidden />} disabled={busy} onClick={() => setAdvisorOpen(true)}>保险顾问</Button>
      </div>
      {error && <Alert className="global-error" type="error" showIcon closable message={error} onClose={() => setError('')} />}
      {loading ? <div className="loading"><Spin size="large" /></div> : !current ? <div className="welcome"><div className="welcome-icon"><CarOutlined /></div><span className="eyebrow">一辆车，一条清晰的办理记录</span><h2>准备好，为你的爱车添份保障。</h2><p>从上传行驶证开始，或者输入车牌查询去年方案。<br />助手会陪你完成每一步。</p><Button type="primary" size="large" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>开始办理</Button><div className="welcome-steps">信息收集 <ArrowRightOutlined /> 方案确认 <ArrowRightOutlined /> 报价核保 <ArrowRightOutlined /> 支付出单</div></div> : <>
        <div className="progress-track">{['车辆信息', '投保方案', '身份材料', '确认报价', '保司核保', '完成支付', '保单明细'].map((label, index) => <div className={index < stageIndex ? 'done' : index === stageIndex ? 'current' : ''} key={label}><span>{index < stageIndex ? <CheckCircleOutlined /> : String(index + 1).padStart(2, '0')}</span><strong>{label}</strong></div>)}</div>
        <div className="content-columns"><main className="case-content"><section className="conversation"><div className="section-title"><span className="agent-avatar"><SafetyCertificateOutlined /></span><div><h2>车险助手</h2><small>有问题直接说，办理进度随时看</small></div><span className="conversation-count">{current.messages.length} 条记录</span></div><div className="messages" ref={messageList} aria-live="polite">{current.messages.map(m => <div className={`chat-message ${m.role}`} key={m.id}><span className="message-role">{m.role === 'user' ? '你' : '明保助手'}</span><div className="message-body"><MarkdownMessage content={m.content} />{m.sources?.length > 0 && <div className="source-chips">{m.sources.map(s => <button key={s.id} onClick={() => setSource(s)}><FileSearchOutlined />{s.sheet} · 第{s.row}行</button>)}</div>}</div></div>)}{busy && <div className="assistant-working"><Spin size="small" />{streamText || '正在处理，请稍候…'}</div>}</div>
          <div className="composer"><Input.TextArea aria-label="给车险助手发送消息" value={text} onChange={e => setText(e.target.value)} placeholder="例如：平安交三，三者200万，明天起保" autoSize={{ minRows: 2, maxRows: 4 }} onPressEnter={e => { if (!e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(); } }} /><div className="composer-footer"><span>Enter 发送 · Shift + Enter 换行</span><Button type="primary" icon={<SendOutlined />} aria-label="发送消息" disabled={!text.trim() || busy} onClick={() => send()}>发送</Button></div></div>
        </section><WorkflowPanel key={`${current.id}:${current.version}`} c={current} user={session.user} busy={busy} run={run} /></main>
        <aside className="context-panel"><div className="context-heading"><span>本次投保</span><Tag>车险</Tag></div><div className="vehicle-outline"><CarOutlined /></div><h2>{current.vehicle.plate || '待确认车辆'}</h2><p className="muted">{current.vehicle.brand || '上传行驶证后显示车辆信息'}</p><div className="context-facts"><span>归属业务员<strong>{current.salesperson_id}</strong></span><span>保险公司<strong>{current.plan.insurer ? `${current.plan.insurer}财险` : '待选择'}</strong></span><span>起保日期<strong>{current.plan.start_date || '待确认'}</strong></span></div><div className="section-divider" /><h3>保障与费用</h3>{quote ? <QuoteItems c={current} /> : <div className="coverage-preview">{current.plan.coverages?.length ? current.plan.coverages.map(v => <div key={v}><CheckCircleOutlined /> {COVERAGES[v]}</div>) : <p className="muted">确认车辆信息后，开始搭配保障。</p>}</div>}<div className="summary-total"><span>{current.quote ? '报价合计' : '预计费用'}</span><strong>{money(quote?.total_cents)}</strong></div><p className="caption">{isDemo() ? '演示报价供流程测试。' : '请核对费用和适用条款后继续办理。'}</p><div className="context-checklist"><div className={current.vehicle_confirmed ? 'checked' : ''}><CheckCircleOutlined />车辆信息已核对</div><div className={current.plan_confirmed ? 'checked' : ''}><CheckCircleOutlined />方案已确认</div><div className={current.identity_confirmed ? 'checked' : ''}><CheckCircleOutlined />身份材料已核对</div><div className={current.info_confirmed ? 'checked' : ''}><CheckCircleOutlined />关键信息已确认</div></div><Button block type="text" onClick={() => setHistoryOpen(true)}>查看办理记录 <ArrowRightOutlined /></Button><div className="help-note"><CustomerServiceOutlined /><div><strong>需要人工协助？</strong><p>识别异常或复杂车辆，可交由归属业务员继续处理。</p></div></div></aside></div>
      </>}
    </div>
    {createOpen && <CreateVehicleModal onClose={() => setCreateOpen(false)} onCreate={async identifier => {
      const created = await post<MotorCase>('/cases', { identifier });
      setCurrent(created);
      setCreateOpen(false);
      setError('');
      try { await refresh(); } catch (reason) { fail(reason); }
    }} />}
    <KnowledgeDrawer open={knowledgeOpen} onClose={() => setKnowledgeOpen(false)} />
    {advisorOpen && (
      <AdvisorDrawer
        onClose={() => setAdvisorOpen(false)}
        onApplication={application => {
          ++sequence.current;
          setCurrent(application);
          setLoading(false);
          setAdvisorOpen(false);
          void refresh().catch(fail);
        }}
        onOpenCase={id => {
          setAdvisorOpen(false);
          void select(id);
        }}
        onError={error => {
          if (error instanceof ApiError && error.status === 401) fail(error);
        }}
      />
    )}
    <Drawer title="回答依据" width={520} open={!!source} onClose={() => setSource(null)}>{source && <><Tag>{source.sheet} · 第{source.row}行</Tag><p className="caption">来源：{source.file}</p><p className="source-content">{source.text}</p><Alert type="info" message="此处展示上传知识库原文；正式业务话术需按保司规则审核。" /></>}</Drawer>
    <Drawer title="办理记录" open={historyOpen} onClose={() => setHistoryOpen(false)}>
      {current && <p>申请编号 <code className="mono">{current.id}</code></p>}
      {current?.events.slice().reverse().map((event, i) => <div className="event-row" key={i}><span>{new Date(event.at).toLocaleString('zh-CN')}</span><p>{event.detail}</p></div>)}
    </Drawer>
    {batchOpen && <BatchModal cases={cases} onClose={() => setBatchOpen(false)} onRefresh={refresh} onSelect={id => { setBatchOpen(false); void select(id); }} />}
  </div>;
}

function BatchModal({ cases, onClose, onRefresh, onSelect }: { cases: CaseSummary[]; onClose: () => void; onRefresh: () => Promise<CaseSummary[]>; onSelect: (id: string) => void }) {
  const [ids, setIds] = useState<string[]>([]), [input, setInput] = useState(''), [action, setAction] = useState('quote'), [reviewed, setReviewed] = useState(false), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [results, setResults] = useState<{ ok: boolean; case_id?: string; identifier?: string; error?: string; case?: MotorCase }[]>([]);
  const [sharedPlan, setSharedPlan] = useState<Plan>({});
  const needsReview = ['confirm_plan', 'confirm_info', 'confirm_vehicle', 'confirm_identity', 'save_plan'].includes(action);
  async function execute(create: boolean) {
    setBusy(true); setError('');
    const preparation = ['lookup_renewal', 'confirm_vehicle', 'confirm_identity', 'save_plan'].includes(action);
    try {
      const result = await post<{ results: typeof results }>(create ? '/batch/create' : preparation ? '/batch/prepare' : '/batch/actions', create ? { identifiers: input.split(/[\n,，;；\s]+/).filter(Boolean) } : preparation ? { case_ids: ids, operation: action, reviewed, ...(action === 'save_plan' ? { plan: sharedPlan } : {}) } : { case_ids: ids, command: { action, reviewed } });
      setResults(result.results); await onRefresh();
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  async function uploadBatch(group: 'license' | 'id', files?: FileList) {
    setBusy(true); setError(''); const output: typeof results = [];
    const kinds = [`${group}_front`, `${group}_back`];
    try {
      for (const id of ids) {
        const title = cases.find(c => c.id === id)!.title;
        try {
          let updated: MotorCase | undefined;
          for (const kind of kinds) {
            const file = files ? Array.from(files).find(f => f.name.startsWith(`${title}_${kind}.`)) : undefined;
            if (files && !file) throw new Error(`缺少 ${title}_${kind}.png/jpg`);
            const body = new FormData(); body.append('kind', kind); body.append('file', file || await (await fetch(`/samples/${kind}.png`)).blob(), file?.name || `${title}_${kind}-DEMO.png`);
            updated = await request<MotorCase>(`/cases/${id}/documents`, { method: 'POST', body });
          }
          output.push({ ok: true, case_id: id, case: updated });
        } catch (e) { output.push({ ok: false, case_id: id, error: (e as Error).message }); }
      }
      setResults(output); await onRefresh();
    } finally { setBusy(false); }
  }
  return <Modal title="业务员 · 批量办理" open width={780} onCancel={onClose} footer={<Button onClick={onClose}>完成</Button>}>
    <p className="muted">每辆车独立校验资料与进度，失败项会保留原因。最多一次处理30辆。</p>
    <div className="batch-create"><Input.TextArea aria-label="批量车牌" value={input} onChange={e => setInput(e.target.value)} placeholder="每行一个车牌或车架号" rows={2} /><Button loading={busy} disabled={!input.trim()} onClick={() => execute(true)}>批量新建</Button></div>
    <div className="batch-list">{cases.map(c => <label key={c.id}><Checkbox disabled={busy} checked={ids.includes(c.id)} onChange={e => { setIds(e.target.checked ? [...ids, c.id] : ids.filter(id => id !== c.id)); setReviewed(false); }} /><strong>{c.title}</strong><Tag>{STAGES[c.stage]}</Tag><Button disabled={busy} size="small" type="link" onClick={() => onSelect(c.id)}>查看资料</Button></label>)}</div>
    <details className="batch-materials"><summary>批量归档材料</summary><p className="caption">文件命名：车牌_license_front.png、车牌_license_back.png；身份证使用 id_front、id_back。按所选车辆自动归档。</p><div className="actions"><label>上传多车行驶证<input aria-label="批量上传行驶证" type="file" multiple accept="image/png,image/jpeg,image/webp" disabled={!ids.length || busy} onChange={e => { if (e.target.files?.length) void uploadBatch('license', e.target.files); }} /></label><label>上传多车身份证<input aria-label="批量上传身份证" type="file" multiple accept="image/png,image/jpeg,image/webp" disabled={!ids.length || busy} onChange={e => { if (e.target.files?.length) void uploadBatch('id', e.target.files); }} /></label></div>{isDemo() && <div className="actions"><Button size="small" disabled={!ids.length || busy} onClick={() => uploadBatch('license')}>批量填入演示行驶证</Button><Button size="small" disabled={!ids.length || busy} onClick={() => uploadBatch('id')}>批量填入演示身份证</Button></div>}</details>
    <div className="inline"><Select aria-label="批量动作" disabled={busy} value={action} onChange={value => { setAction(value); setReviewed(false); }} options={[{ value: 'lookup_renewal', label: '查询上年记录' }, { value: 'confirm_vehicle', label: '确认已审阅车辆信息' }, { value: 'use_last_year', label: '沿用去年方案' }, { value: 'save_plan', label: '设置共同投保方案' }, { value: 'confirm_plan', label: '确认已审阅方案' }, { value: 'confirm_identity', label: '确认已审阅身份信息' }, { value: 'confirm_info', label: '确认已核对资料' }, { value: 'quote', label: '报价并核保' }, { value: 'resubmit', label: '补件后重新核保' }, { value: 'create_payment', label: '创建支付订单' }, { value: 'verify_payment', label: '核验支付并出单' }, { value: 'handoff', label: '转人工处理' }]} /><Button type="primary" loading={busy} disabled={!ids.length || ids.length > 30 || (needsReview && !reviewed)} onClick={() => execute(false)}>处理 {ids.length} 辆车</Button></div>
    {action === 'save_plan' && <div className="batch-shared-plan"><label className="field-label">统一保司与险种（逐车审阅后确认）</label><Select placeholder="选择保司" value={sharedPlan.insurer} onChange={value => { setSharedPlan({ ...sharedPlan, insurer: value }); setReviewed(false); }} options={['平安', '人保', '太平洋'].map(value => ({ value, label: value }))} /><Checkbox.Group className="coverage-options" value={sharedPlan.coverages} options={Object.entries(COVERAGES).map(([value, label]) => ({ value, label }))} onChange={value => { setSharedPlan({ ...sharedPlan, coverages: value as Plan['coverages'] }); setReviewed(false); }} /><div className="form-grid">{(['third_party_amount', 'damage_amount', 'seat_amount', 'medical_amount'] as const).map((key, i) => <label key={key} className="field-label">{['三者保额（元）', '车损保额（元）', '每座保额（元）', '医保外保额（元）'][i]}<InputNumber value={sharedPlan[key]} onChange={value => { setSharedPlan({ ...sharedPlan, [key]: value }); setReviewed(false); }} /></label>)}<label className="field-label">起保日期<Input type="date" value={sharedPlan.start_date || ''} onChange={e => { setSharedPlan({ ...sharedPlan, start_date: e.target.value }); setReviewed(false); }} /></label><label className="field-label">现有交强险到期日（单商业必填）<Input type="date" value={sharedPlan.existing_compulsory_end || ''} onChange={e => { setSharedPlan({ ...sharedPlan, existing_compulsory_end: e.target.value }); setReviewed(false); }} /></label></div></div>}
    {needsReview && <Checkbox className="batch-review" checked={reviewed} onChange={e => setReviewed(e.target.checked)}>我已逐车审阅选中车辆的方案及资料</Checkbox>}
    {error && <Alert type="error" message={error} />}<div className="batch-results">{results.map((r, i) => <div key={i}><Tag color={r.ok ? 'success' : 'error'}>{r.ok ? '完成' : '待处理'}</Tag><span>{r.case?.title || r.identifier || cases.find(c => c.id === r.case_id)?.title || '车辆'}</span><p>{r.error || '操作成功'}</p></div>)}</div>
  </Modal>;
}

function Checkout({ caseId, onLogout }: { caseId: string; onLogout: () => void }) {
  const demo = isDemo();
  const session = readSession();
  const [c, setCase] = useState<MotorCase | null>(null), [busy, setBusy] = useState(false), [paid, setPaid] = useState(false), [reference, setReference] = useState(''), [error, setError] = useState('');
  useEffect(() => { request<MotorCase>(`/cases/${caseId}`).then(setCase).catch(e => setError(e.message)); }, [caseId]);
  const offline = c?.payment?.mode === 'offline';
  const recorded = Boolean(c?.payment?.reference);
  const canRecord = offline && session?.user.role === 'salesperson';
  async function register() {
    setBusy(true); setError('');
    try { setCase(await post<MotorCase>(`/cases/${caseId}/payment/offline`, { reference })); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  return <main className="checkout-shell"><Brand /><section className="checkout-card">
    {demo ? <Tag color="orange">DEMO 独立收银台</Tag> : offline ? <Tag color="blue">线下收款登记</Tag> : <Tag color="green">支付网关</Tag>}
    <h1>{paid ? '演示支付成功' : demo ? '确认本次支付' : offline ? '登记本次收款' : '前往支付网关'}</h1>
    <p className="muted">{demo ? '模拟第三方支付跳转。本页面不会扣款。' : offline ? '客户线下转账或扫码付款后，由业务员在此登记收款凭证号；系统核对金额一致后生成承保确认书。' : '实际扣款由支付服务商完成，本页不处理资金。'}</p>
    {error && <Alert type="error" showIcon message={error} />}
    {c?.payment ? <>
      <div className="checkout-amount">{money(c.payment.amount_cents)}</div>
      <dl className="key-info"><div><dt>车辆</dt><dd>{c.title}</dd></div><div><dt>收款单号</dt><dd className="mono">{c.payment.id}</dd></div>{offline && c.payment.collector && <div><dt>收款方式</dt><dd>{c.payment.collector}</dd></div>}</dl>
      {demo
        ? (!paid ? <Button block type="primary" size="large" loading={busy} onClick={async () => { setBusy(true); setError(''); try { await post(`/demo/cases/${caseId}/pay`, { token: c.payment!.token }); setPaid(true); } catch (e) { setError((e as Error).message); } finally { setBusy(false); } }}>模拟支付成功</Button> : <Alert type="success" showIcon message="支付结果已记录，请返回工作台核验并出单。" />)
        : offline
          ? (recorded || c.payment.reference
            ? <Alert type="success" showIcon message={`收款凭证 ${c.payment.reference || reference} 已登记，请返回工作台核验支付并生成确认书。`} />
            : canRecord
              ? <><label className="field-label" htmlFor="payment-reference">收款凭证号</label><Input id="payment-reference" size="large" value={reference} onChange={e => setReference(e.target.value)} placeholder="银行流水号或收款单号，至少 4 位" /><Button block type="primary" size="large" loading={busy} disabled={reference.trim().length < 4} onClick={() => void register()}>登记收款</Button></>
              : <Alert type="info" showIcon message="请由归属业务员登记收款凭证，再返回工作台核验出单。" />)
          : <Button block type="primary" size="large" href={c.payment.url} target="_blank" rel="noopener noreferrer">前往支付网关</Button>}
      <Button block className="return-button" href="/">返回车险工作台</Button>
    </> : !error ? <Empty description="没有待支付订单" /> : <Button onClick={onLogout}>重新登录</Button>}
  </section></main>;
}
