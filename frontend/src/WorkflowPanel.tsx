import { useState } from 'react';
import { isDemo } from './config';
import { Alert, Button, Checkbox, Form, Input, InputNumber, Select, Tabs, Tag } from 'antd';
import { CheckCircleOutlined, CloudUploadOutlined, DownloadOutlined, FileProtectOutlined, SafetyCertificateOutlined } from '@ant-design/icons';
import { download, post, put, request } from './api';
import { COVERAGES, mask, money, type Coverage, type MotorCase, type Plan, type User } from './types';

type Run = (work: () => Promise<MotorCase>, success?: string) => Promise<void>;
interface Props { c: MotorCase; user: User; busy: boolean; run: Run }
const DOCS: Record<string, string> = { license_front: '行驶证正页', license_back: '行驶证副页', id_front: '身份证人像面', id_back: '身份证国徽面', inspection_photo: '检车照片', inspection_video: '验车视频', transfer_proof: '过户凭证' };
const required = [{ required: true, message: '请填写或选择此项' }];

async function upload(c: MotorCase, kind: string, file: File | Blob, name: string) {
  const body = new FormData(); body.append('kind', kind); body.append('file', file, name);
  return request<MotorCase>(`/cases/${c.id}/documents`, { method: 'POST', body });
}

function UploadSlot({ c, kind, run, busy }: Props & { kind: string }) {
  const doc = c.documents[kind];
  return <div className={`upload-slot ${doc ? 'uploaded' : ''}`}>
    {doc ? <CheckCircleOutlined /> : <CloudUploadOutlined />}
    <strong>{DOCS[kind]}</strong><span>{doc?.name || (kind === 'inspection_video' ? 'MP4 · 不超过20MB' : 'JPG / PNG / WebP · 不超过20MB')}</span>
    <label className="upload-control">{doc ? '重新上传' : '选择文件'}<input aria-label={`上传${DOCS[kind]}`} disabled={busy} type="file" accept={kind === 'inspection_video' ? 'video/mp4' : 'image/png,image/jpeg,image/webp'} onChange={e => { const file = e.target.files?.[0]; if (file) void run(() => upload(c, kind, file, file.name)); e.target.value = ''; }} /></label>
  </div>;
}

function SampleButton({ c, run, busy, kinds }: Props & { kinds: string[] }) {
  if (!isDemo()) return null;
  return <Button size="small" disabled={busy} onClick={() => run(async () => {
    let result = c;
    for (const kind of kinds) { const response = await fetch(`/samples/${kind}.png`); if (!response.ok) throw new Error('演示材料加载失败'); result = await upload(c, kind, await response.blob(), `${DOCS[kind]}-DEMO.png`); }
    return result;
  })}>使用演示{ kinds[0].startsWith('license') ? '行驶证' : kinds[0].startsWith('id_') ? '身份证' : '验车照片' }</Button>;
}

export function WorkflowPanel(props: Props) {
  const { c, busy } = props;
  return <section className="workflow-panel"><div className="panel-eyebrow"><FileProtectOutlined /> 办理面板 <span>每一步自动保存</span></div>
    <fieldset disabled={busy}>
      {c.stage === 'collect' && <Collect {...props} />}
      {c.stage === 'recommend' && <PlanForm {...props} />}
      {c.stage === 'identity' && <IdentityForm {...props} />}
      {c.stage === 'review' && <Review {...props} />}
      {c.stage === 'inspection' && <Inspection {...props} />}
      {c.stage === 'payment' && <Payment {...props} />}
      {c.stage === 'issued' && <PolicyView {...props} />}
      {c.stage === 'human' && <Human {...props} />}
    </fieldset>
  </section>;
}

function Collect(props: Props) {
  const { c, run, busy } = props;
  const [identifier, setIdentifier] = useState(c.vehicle.plate || c.vehicle.vin || '');
  const [form] = Form.useForm();
  const energy = Form.useWatch('energy', form), loan = Form.useWatch('is_loan', form), transfer = Form.useWatch('is_transfer', form);
  return <><h2>先认识一下你的车</h2><p className="muted">上传行驶证，或查询上年的投保记录。</p>
    <Tabs defaultActiveKey={c.renewal ? 'renewal' : 'new'} items={[
      { key: 'new', label: '新客户 · 上传证件', children: <><div className="upload-grid"><UploadSlot {...props} kind="license_front" /><UploadSlot {...props} kind="license_back" /></div>{isDemo() && <div className="demo-tools"><span>演示 OCR 使用固定样例信息，不读取真实证件内容。</span><SampleButton {...props} kinds={['license_front', 'license_back']} /></div>}</> },
      { key: 'renewal', label: '老客户 · 续保查询', children: <div className="renewal-box"><label htmlFor="renewal-id">车牌号或17位车架号</label><div className="inline"><Input id="renewal-id" value={identifier} onChange={e => setIdentifier(e.target.value)} placeholder="例如 沪A12345" /><Button type="primary" loading={busy} onClick={() => run(() => post(`/cases/${c.id}/renewal`, { identifier }))}>查询上年信息</Button></div>{isDemo() && <small>演示记录：沪A12345 / 粤B12345</small>}{c.renewal && <Alert showIcon type="success" message={`已查到上年保单 · 到期日 ${c.renewal.expires_on}`} />}</div> },
    ]} />
    {(c.documents.license_front || c.renewal) && <><div className="section-divider" /><h3>核对车辆信息</h3><Form form={form} layout="vertical" initialValues={c.vehicle} onFinish={values => run(() => put(`/cases/${c.id}/vehicle`, values))}>
      <div className="form-grid"><Form.Item name="plate" label="车牌号（未上牌可留空）"><Input /></Form.Item><Form.Item name="vin" label="车架号 VIN" rules={required}><Input maxLength={17} /></Form.Item>
        <Form.Item name="owner_name" label="车主姓名" rules={required}><Input /></Form.Item><Form.Item name="brand" label="车辆品牌型号" rules={required}><Input /></Form.Item>
        <Form.Item name="registration_date" label="初次登记日期" rules={required}><Input type="date" /></Form.Item><Form.Item name="license_valid_until" label="行驶证有效期至" rules={required}><Input type="date" /></Form.Item>
        <Form.Item name="use_type" label="使用性质" rules={required}><Select options={['家庭自用', '营运'].map(value => ({ value, label: value }))} /></Form.Item><Form.Item name="vehicle_type" label="车辆类型" rules={required}><Select options={['客车', '货车', '特种车'].map(value => ({ value, label: value }))} /></Form.Item>
        <Form.Item name="seats" label="核载座位数" rules={required}><InputNumber min={1} max={60} /></Form.Item><Form.Item name="energy" label="能源类型" rules={required}><Select options={['燃油', '纯电', '混动'].map(value => ({ value, label: value }))} /></Form.Item>
        {energy !== '燃油' && <Form.Item name="battery_type" label="电池类型" rules={required}><Select options={['磷酸铁锂', '三元锂', '其他'].map(value => ({ value, label: value }))} /></Form.Item>}
        <Form.Item name="previous_claims" label="上年出险次数" rules={required}><InputNumber min={0} max={100} /></Form.Item><Form.Item name="previous_insurer" label="上年保司（新车填写“首次投保”）" rules={required}><Input /></Form.Item>
        <Form.Item name="is_loan" label="是否贷款车" rules={required}><Select options={[{ value: false, label: '否' }, { value: true, label: '是' }]} /></Form.Item>{loan && <Form.Item name="lender" label="贷款机构全称" rules={required}><Input /></Form.Item>}
        <Form.Item name="is_transfer" label="是否过户车" rules={required}><Select options={[{ value: false, label: '否' }, { value: true, label: '是' }]} /></Form.Item>{transfer && <Form.Item name="transfer_date" label="过户日期" rules={required}><Input type="date" /></Form.Item>}
        <Form.Item name="modified" label="是否改装" rules={required}><Select options={[{ value: false, label: '否' }, { value: true, label: '是' }]} /></Form.Item>
      </div>
      <div className="actions"><Button htmlType="submit" type="primary" loading={busy}>确认车辆信息，继续</Button><Button onClick={() => run(() => post(`/cases/${c.id}/actions`, { action: 'handoff', reason: '用户反馈行驶证 OCR 识别不正确' }))}>识别有误，转人工</Button></div>
    </Form></>}
  </>;
}

function PlanForm({ c, run, busy }: Props) {
  const [form] = Form.useForm();
  const chosen: Coverage[] = Form.useWatch('coverages', form) || [];
  const [reviewed, setReviewed] = useState(false), [dirty, setDirty] = useState(false);
  return <><h2>把保障，配成你需要的样子</h2><p className="muted">也可以在对话里说：“把三者改到200万”。保存后显示预计费用。</p>
    <div className="actions compact"><Button onClick={() => run(() => post(`/cases/${c.id}/actions`, { action: 'recommend' }))}>获取搭配建议</Button>{c.renewal && <Button onClick={() => run(() => post(`/cases/${c.id}/actions`, { action: 'use_last_year' }))}>沿用去年方案</Button>}</div>
    {c.recommendation && <div className="recommendation-card"><Tag>待你选择的建议</Tag><h3>{c.recommendation.plan.insurer} · {c.recommendation.plan.coverages?.map(v => COVERAGES[v]).join(' + ')}</h3><p>{c.recommendation.reason}</p><div className="inline spread"><strong>{money(c.recommendation.estimate?.total_cents)} <small>演示预计费用</small></strong><Button disabled={busy} onClick={() => run(() => post(`/cases/${c.id}/actions`, { action: 'accept_recommendation' }))}>采用建议并补充日期</Button></div></div>}
    <Form form={form} layout="vertical" initialValues={c.plan} onValuesChange={() => { setDirty(true); setReviewed(false); }} onFinish={(values: Plan) => run(() => put(`/cases/${c.id}/plan`, values), '方案已保存，请确认')}>
      <Form.Item name="insurer" label="保险公司" rules={required}><Select placeholder="选择保险公司" options={['平安', '人保', '太平洋'].map(value => ({ value, label: `${value}财险` }))} /></Form.Item>
      <Form.Item name="coverages" label="参保险种" rules={required}><Checkbox.Group className="coverage-options" options={Object.entries(COVERAGES).map(([value, label]) => ({ value, label }))} /></Form.Item>
      <div className="form-grid">
        {chosen.includes('third_party') && <Form.Item name="third_party_amount" label="三者保额" rules={required}><Select placeholder="请选择" options={[100, 200, 300, 500, 1000].map(v => ({ value: v * 10000, label: `${v}万元` }))} /></Form.Item>}
        {chosen.includes('damage') && <Form.Item name="damage_amount" label="车损保额（元）" rules={required}><InputNumber min={1000} max={10000000} placeholder="按车辆价值填写" /></Form.Item>}
        {(chosen.includes('driver') || chosen.includes('passenger')) && <Form.Item name="seat_amount" label="每座保额" rules={required}><Select options={[1, 5, 10, 20, 50, 100].map(v => ({ value: v * 10000, label: `${v}万元/座` }))} /></Form.Item>}
        {chosen.includes('medical') && <Form.Item name="medical_amount" label="三者医保外保额（元）" rules={required}><InputNumber min={10000} max={1000000} /></Form.Item>}
        <Form.Item name="start_date" label="起保日期" rules={required}><Input type="date" /></Form.Item>
        {chosen.length > 0 && !chosen.includes('compulsory') && <Form.Item name="existing_compulsory_end" label="现有交强险到期日" rules={required}><Input type="date" /></Form.Item>}
      </div><Button htmlType="submit" loading={busy}>保存方案并查看预计费用</Button>
    </Form>
    {c.vehicle.is_transfer && <div className="transfer-upload"><UploadSlot c={c} run={run} busy={busy} user={{} as User} kind="transfer_proof" /></div>}
    <div className="confirm-block"><Checkbox checked={reviewed} disabled={dirty || !c.plan.start_date} onChange={e => setReviewed(e.target.checked)}>我已核对保司、险种、保额和起保日</Checkbox><Button type="primary" disabled={!reviewed || dirty} loading={busy} onClick={() => run(() => post(`/cases/${c.id}/actions`, { action: 'confirm_plan', reviewed }))}>确认方案，继续</Button></div>
  </>;
}

function IdentityForm(props: Props) {
  const { c, run, busy } = props;
  return <><h2>补充投保身份材料</h2><p className="muted">请上传投保人的身份证正反面，确认车主、投保人与被保险人的关系。</p><div className="upload-grid"><UploadSlot {...props} kind="id_front" /><UploadSlot {...props} kind="id_back" /></div>
    {isDemo() && <div className="demo-tools"><span>演示模式请使用样例材料。</span><SampleButton {...props} kinds={['id_front', 'id_back']} /></div>}
    {c.documents.id_front && <Form layout="vertical" initialValues={c.identity} onFinish={values => run(() => put(`/cases/${c.id}/identity`, values))}><div className="form-grid">
      <Form.Item name="applicant_name" label="投保人姓名" rules={required}><Input /></Form.Item><Form.Item name="applicant_id" label="投保人证件号" rules={required}><Input.Password visibilityToggle /></Form.Item>
      <Form.Item name="insured_name" label="被保险人姓名" rules={required}><Input /></Form.Item><Form.Item name="insured_id" label="被保险人证件号" rules={required}><Input.Password visibilityToggle /></Form.Item>
      <Form.Item name="owner_id" label="车主证件号" rules={required}><Input.Password visibilityToggle /></Form.Item><Form.Item name="phone" label="联系电话" rules={required}><Input /></Form.Item>
      <Form.Item name="relation" label="投保人与车主关系" rules={required}><Input placeholder="本人 / 配偶 / 子女等" /></Form.Item><Form.Item name="insured_relation" label="被保险人与投保人关系" rules={required}><Input placeholder="本人 / 配偶 / 子女等" /></Form.Item>
    </div><div className="actions"><Button type="primary" htmlType="submit" loading={busy}>确认身份信息</Button><Button onClick={() => run(() => post(`/cases/${c.id}/actions`, { action: 'handoff', reason: '身份证 OCR 识别有误' }))}>识别有误，转人工</Button></div></Form>}
  </>;
}

export function KeyInfo({ c }: { c: MotorCase }) {
  return <dl className="key-info"><div><dt>车辆</dt><dd>{c.vehicle.plate || c.vehicle.vin} · {c.vehicle.brand}</dd></div><div><dt>车架号</dt><dd className="mono">{c.vehicle.vin}</dd></div><div><dt>使用性质</dt><dd>{c.vehicle.use_type} / {c.vehicle.energy} / {c.vehicle.seats}座</dd></div><div><dt>投保人</dt><dd>{c.identity.applicant_name} · {mask(c.identity.applicant_id)}</dd></div><div><dt>被保险人</dt><dd>{c.identity.insured_name} · {mask(c.identity.insured_id)}</dd></div><div><dt>保险公司</dt><dd>{c.plan.insurer}财险</dd></div><div><dt>保障组合</dt><dd>{c.plan.coverages?.map(v => COVERAGES[v]).join(' + ')}</dd></div><div><dt>起保日期</dt><dd>{c.plan.start_date || '待确认'}</dd></div></dl>;
}

function Review({ c, run, busy }: Props) {
  const [reviewed, setReviewed] = useState(false), [scenario, setScenario] = useState('normal');
  return <><h2>报价前，最后核对一次</h2><KeyInfo c={c} /><div className="material-list">{['license_front', 'license_back', 'id_front', 'id_back'].map(kind => <Tag color={c.documents[kind] || (c.renewal && kind.startsWith('license')) ? 'success' : 'warning'} key={kind}><CheckCircleOutlined /> {DOCS[kind]}{!c.documents[kind] && c.renewal && kind.startsWith('license') ? '（历史核验）' : ''}</Tag>)}</div>
    <div className="confirm-block"><Checkbox checked={reviewed || c.info_confirmed} disabled={c.info_confirmed} onChange={e => setReviewed(e.target.checked)}>已核对以上信息及投保影像，确认用于本次报价</Checkbox>{!c.info_confirmed && <Button disabled={!reviewed} onClick={() => run(() => post(`/cases/${c.id}/actions`, { action: 'confirm_info', reviewed }))}>确认关键信息</Button>}</div>
    {isDemo() && <><label className="field-label" htmlFor="underwriting-scenario">核保场景（演示）</label><Select id="underwriting-scenario" value={scenario} onChange={setScenario} options={[{ value: 'normal', label: '正常通过' }, { value: 'inspection', label: '需要检车照片或视频' }, { value: 'rejected', label: '拒保，转人工核查' }]} /></>}
    <div className="actions"><Button type="primary" loading={busy} disabled={!c.info_confirmed} onClick={() => run(() => post(`/cases/${c.id}/actions`, { action: 'quote', ...(isDemo() ? { scenario } : {}) }))}>获取报价并提交核保</Button><Button onClick={() => run(() => post(`/cases/${c.id}/actions`, { action: 'reopen_plan' }))}>调整方案</Button></div>
  </>;
}

function Inspection(props: Props) {
  const { c, run, busy } = props;
  return <><h2>补充验车材料</h2><Alert type="warning" showIcon message={c.underwriting?.reason} /><div className="upload-grid"><UploadSlot {...props} kind="inspection_photo" /><UploadSlot {...props} kind="inspection_video" /></div><SampleButton {...props} kinds={['inspection_photo']} /><div className="actions"><Button loading={busy} type="primary" onClick={() => run(() => post(`/cases/${c.id}/actions`, { action: 'resubmit' }))}>重新提交核保</Button><Button onClick={() => run(() => post(`/cases/${c.id}/actions`, { action: 'quote', scenario: 'inspection' }))}>报价过期，重新报价</Button></div></>;
}

function Payment({ c, run, busy }: Props) {
  const actions = `/cases/${c.id}/actions`;
  const payment = c.payment;
  const offline = payment?.mode === 'offline';
  // Native collections have no external payment URL. Their voucher is entered in this app.
  const checkoutUrl = offline ? `/?checkout=${encodeURIComponent(c.id)}` : payment?.url;

  return (
    <>
      <div className="success-symbol"><SafetyCertificateOutlined /></div>
      <h2>核保通过，等待收款核验</h2>
      <div className="payment-total"><span>本次应付</span><strong>{money(c.quote?.total_cents)}</strong></div>
      <QuoteItems c={c} />
      <div className="actions">
        {payment ? (
          <>
            {checkoutUrl && (
              <Button type="primary" href={checkoutUrl} target="_blank" rel="noopener noreferrer">
                {offline ? '打开收款登记' : '打开支付收银台'}
              </Button>
            )}
            <Button loading={busy} onClick={() => run(() => post(actions, { action: 'verify_payment' }))}>
              {offline ? '核验收款并生成确认书' : '核验支付并出单'}
            </Button>
            <Button disabled={busy} onClick={() => run(() => post(actions, { action: 'cancel_payment' }))}>
              取消未支付订单，重新报价
            </Button>
          </>
        ) : (
          <>
            <Button type="primary" loading={busy} onClick={() => run(() => post(actions, { action: 'create_payment' }))}>
              确认费用，创建支付订单
            </Button>
            <Button onClick={() => run(() => post(actions, { action: 'quote' }))}>重新获取报价</Button>
          </>
        )}
      </div>
      <p className="caption">收款结果以服务端核验为准。</p>
    </>
  );
}

export function QuoteItems({ c }: { c: MotorCase }) {
  const quote = c.quote || c.estimate;
  return <>{quote && <div className="quote-items">{quote.items.map(item => <div key={item.code}><span>{item.name}</span><strong>{money(item.premium_cents)}</strong></div>)}<div><span>车船税</span><strong>{money(quote.tax_cents)}</strong></div></div>}</>;
}

function PolicyView({ c }: Props) {
  const policy = c.policy!;
  const [error, setError] = useState('');
  return <><div className="success-symbol"><CheckCircleOutlined /></div><div className="inline spread"><h2>{isDemo() ? '保单已生成' : '承保确认书已生成'}</h2>{isDemo() ? <Tag color="orange">DEMO 演示保单</Tag> : <Tag color="green">待保司承保</Tag>}</div><p className="mono">{policy.number}</p><KeyInfo c={c} /><QuoteItems c={c} /><div className="payment-total"><span>实付金额</span><strong>{money(policy.quote.total_cents)}</strong></div><p>保障期间：{policy.effective_at.replace('T', ' ').slice(0, 19)} 至 {policy.expires_at.replace('T', ' ').slice(0, 19)}</p><ul className="policy-notes">{policy.maintenance.map(note => <li key={note}>{note}</li>)}</ul><Button type="primary" icon={<DownloadOutlined />} onClick={() => download(`/cases/${c.id}/policy.pdf`, `${c.title}-${isDemo() ? '保单明细' : '投保确认书'}.pdf`).catch(e => setError(e.message))}>{isDemo() ? '下载保单明细' : '下载投保确认书'}</Button>{error && <Alert type="error" message={error} />}</>;
}

function Human({ c, user, run, busy }: Props) {
  const [note, setNote] = useState('');
  return <><h2>已交由人工协助</h2><Alert showIcon type="warning" message={c.handoff?.reason} /><dl className="key-info"><div><dt>工单号</dt><dd className="mono">{c.handoff?.id}</dd></div><div><dt>归属业务员</dt><dd>{c.salesperson_id}</dd></div><div><dt>状态</dt><dd>{c.handoff?.status === 'resolved' ? '已处理，等待恢复' : '等待人工处理'}</dd></div>{c.handoff?.resolution && <div><dt>处理意见</dt><dd>{c.handoff.resolution}</dd></div>}</dl>
    {user.role === 'salesperson' ? c.handoff?.status === 'open' ? <><Input.TextArea aria-label="人工处理结论" value={note} onChange={e => setNote(e.target.value)} placeholder="填写核对结果和后续处理意见" rows={3} /><div className="actions"><Button type="primary" loading={busy} disabled={note.trim().length < 2} onClick={() => run(() => post(`/cases/${c.id}/handoff/resolve`, { note }))}>提交处理结论</Button></div></> : <Button type="primary" loading={busy} onClick={() => run(() => post(`/cases/${c.id}/actions`, { action: 'resume' }))}>恢复办理流程</Button> : <p className="muted">归属业务员处理后，这条会话会继续保留全部资料。可在页面重新获得焦点时查看最新进度。</p>}
  </>;
}
