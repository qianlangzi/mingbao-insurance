import React from 'react';
import ReactDOM from 'react-dom/client';
import { App as AntApp, ConfigProvider } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import App from './App';
import { loadConfig } from './config';
import 'antd/dist/reset.css';
import './styles.css';

void loadConfig().then(() => {
  ReactDOM.createRoot(document.getElementById('root')!).render(
    <React.StrictMode><ConfigProvider locale={zhCN} theme={{ token: { colorPrimary: '#215e49', colorInfo: '#215e49', borderRadius: 8, fontFamily: '"Microsoft YaHei", "PingFang SC", sans-serif' } }}><AntApp><App /></AntApp></ConfigProvider></React.StrictMode>,
  );
});
