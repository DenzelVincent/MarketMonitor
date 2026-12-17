<template>
  <div class="layout">
    <header class="header">
      <h1 class="brand">MarketMonitor 市场监测看板</h1>
      <nav class="nav">
        <RouterLink to="/market" class="nav-link">市场总览</RouterLink>
        <RouterLink to="/sectors" class="nav-link">行业与概念</RouterLink>
        <RouterLink to="/strategies" class="nav-link">策略管理</RouterLink>
        <RouterLink to="/candidates" class="nav-link">候选与报告</RouterLink>
        <RouterLink to="/tracking" class="nav-link">胜率统计</RouterLink>
        <RouterLink to="/settings" class="nav-link">配置</RouterLink>
      </nav>
    </header>
    <main class="main">
      <RouterView />
    </main>
    <footer class="footer">
      数据来源为本地落库的同花顺公开数据与系统计算结果，仅供研究参考，非投资建议。
    </footer>
  </div>
</template>

<script setup>
import { RouterLink, RouterView } from 'vue-router'
</script>

<style>
* {
  box-sizing: border-box;
}

body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC',
    'Microsoft YaHei', sans-serif;
  background: #f4f6f9;
  color: #1f2933;
}

.layout {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
}

.header {
  background: #102a43;
  color: #ffffff;
  padding: 12px 24px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 16px;
}

.brand {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
}

.nav {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.nav-link {
  color: #d9e2ec;
  text-decoration: none;
  padding: 6px 12px;
  border-radius: 4px;
  font-size: 14px;
}

.nav-link:hover {
  background: rgba(255, 255, 255, 0.12);
}

.nav-link.router-link-active {
  background: #2f80ed;
  color: #ffffff;
}

.main {
  flex: 1;
  padding: 20px 24px;
}

.footer {
  padding: 12px 24px;
  font-size: 12px;
  color: #627d98;
  border-top: 1px solid #d9e2ec;
  background: #ffffff;
}

.card {
  background: #ffffff;
  border: 1px solid #d9e2ec;
  border-radius: 8px;
  padding: 16px;
  margin-bottom: 16px;
}

.card h2,
.card h3 {
  margin-top: 0;
  font-size: 16px;
}

.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: 12px;
}

.metric {
  background: #f8fafc;
  border: 1px solid #e4e7eb;
  border-radius: 6px;
  padding: 10px 12px;
}

.metric-label {
  font-size: 12px;
  color: #627d98;
}

.metric-value {
  margin-top: 4px;
  font-size: 16px;
  font-weight: 600;
  word-break: break-all;
}

.toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}

input,
select,
textarea,
button {
  font-family: inherit;
  font-size: 14px;
}

input,
select,
textarea {
  border: 1px solid #cbd2d9;
  border-radius: 4px;
  padding: 6px 8px;
}

button {
  border: none;
  border-radius: 4px;
  padding: 7px 14px;
  background: #2f80ed;
  color: #ffffff;
  cursor: pointer;
}

button:disabled {
  background: #9fb3c8;
  cursor: not-allowed;
}

button.secondary {
  background: #627d98;
}

.error {
  color: #c53030;
  background: #fff5f5;
  border: 1px solid #feb2b2;
  border-radius: 4px;
  padding: 8px 10px;
  margin-bottom: 12px;
}

.muted {
  color: #627d98;
  font-size: 13px;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

th,
td {
  border-bottom: 1px solid #e4e7eb;
  padding: 6px 8px;
  text-align: left;
  vertical-align: top;
}

th {
  background: #f8fafc;
  color: #486581;
  font-weight: 600;
}

tr.clickable {
  cursor: pointer;
}

tr.clickable:hover {
  background: #f0f5ff;
}

.table-wrap {
  overflow-x: auto;
}

pre {
  background: #f8fafc;
  border: 1px solid #e4e7eb;
  border-radius: 4px;
  padding: 10px;
  overflow-x: auto;
  font-size: 12px;
  white-space: pre-wrap;
  word-break: break-all;
}

.chart {
  width: 100%;
  height: 300px;
}

.split {
  display: grid;
  grid-template-columns: 280px 1fr;
  gap: 16px;
}

@media (max-width: 900px) {
  .split {
    grid-template-columns: 1fr;
  }
}

.list-item {
  padding: 8px;
  border: 1px solid #e4e7eb;
  border-radius: 6px;
  margin-bottom: 8px;
  cursor: pointer;
}

.list-item.active {
  border-color: #2f80ed;
  background: #f0f5ff;
}

.chat-box {
  max-height: 260px;
  overflow-y: auto;
  border: 1px solid #e4e7eb;
  border-radius: 4px;
  padding: 8px;
  margin-bottom: 8px;
  background: #fbfcfd;
}

.chat-entry {
  margin-bottom: 8px;
  font-size: 13px;
}

.chat-role {
  font-weight: 600;
  color: #486581;
}
</style>
