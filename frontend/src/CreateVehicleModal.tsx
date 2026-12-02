import { useRef, useState } from 'react';
import { Form, Input, Modal } from 'antd';

const PLATE = /^[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼][A-Z][A-HJ-NP-Z0-9]{5,6}$/;
const VIN = /^[A-HJ-NPR-Z0-9]{17}$/;

interface Props {
  onCreate: (identifier: string) => Promise<void>;
  onClose: () => void;
}

export function CreateVehicleModal({ onCreate, onClose }: Props) {
  const [identifier, setIdentifier] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [composing, setComposing] = useState(false);
  const composingRef = useRef(false);
  const pendingRef = useRef(false);

  async function submit() {
    if (composingRef.current || pendingRef.current) return;
    // 输入时保持原始值，避免改写 IME 的组合文本；规范化只发生在提交边界。
    const normalized = identifier.normalize('NFKC').replace(/[\s·.]/g, '').toUpperCase();
    if (normalized && !PLATE.test(normalized) && !VIN.test(normalized)) {
      setError('请输入完整车牌号（如沪A12345、粤BD12345）或17位车架号；也可以留空后上传行驶证。');
      return;
    }
    pendingRef.current = true;
    setPending(true);
    setError('');
    try {
      await onCreate(normalized);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '创建失败，请稍后重试');
    } finally {
      pendingRef.current = false;
      setPending(false);
    }
  }

  return <Modal title="新建车辆会话" open confirmLoading={pending} okText="开始办理" cancelText="取消"
    closable={!pending} maskClosable={!pending} keyboard={!pending} cancelButtonProps={{ disabled: pending }}
    okButtonProps={{ disabled: composing }} onCancel={onClose} onOk={() => void submit()}>
    <p>填写车牌或车架号，也可以留空后上传行驶证。</p>
    <Form layout="vertical">
      <Form.Item label="车牌号或车架号（可留空）" htmlFor="new-vehicle-identifier" validateStatus={error ? 'error' : undefined}
        help={error ? <span role="alert" id="new-vehicle-error">{error}</span> : undefined}>
        <Input id="new-vehicle-identifier" aria-label="新会话车牌号" aria-invalid={Boolean(error)}
          aria-describedby={error ? 'new-vehicle-error' : undefined} autoComplete="off" disabled={pending}
          value={identifier} placeholder="例如 沪A12345" onChange={event => { setIdentifier(event.target.value); setError(''); }}
          onCompositionStart={() => { composingRef.current = true; setComposing(true); }}
          onCompositionEnd={event => { composingRef.current = false; setComposing(false); setIdentifier(event.currentTarget.value); }}
          onPressEnter={event => {
            if (composingRef.current || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
            event.preventDefault();
            void submit();
          }} />
      </Form.Item>
    </Form>
  </Modal>;
}
