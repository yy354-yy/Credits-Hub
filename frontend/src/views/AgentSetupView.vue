<script setup lang="ts">
import GatewayNav from '@/components/GatewayNav.vue'
import { computed, onMounted, ref } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import PageHeader from '@/components/chronicle/PageHeader.vue'
import CopyButton from '@/components/CopyButton.vue'
import { getGatewayChannels } from '@/api/endpoints'
import type { GatewayChannel } from '@/api/types'
import { channelModelsState, visibleGatewayChannels } from '@/utils/gatewayChannels'

/** 密钥占位：真实密钥在「API 网关」页新建，只在创建时显示一次。 */
const KEY_PLACEHOLDER = 'sk-hub-你的密钥'

const channels = ref<GatewayChannel[]>([])
const guides = ['Claude Code', 'Codex CLI', '编辑器', '桌面客户端', 'SDK', '可用模型', '常见问题']
const guide = ref(guides[0])
const loading = ref(false)
const channelsError = ref<string | null>(null)

const origin = computed(() => (typeof window === 'undefined' ? '' : window.location.origin))
const openaiBase = computed(() => `${origin.value}/v1`)

/* 通道前缀映射：platform 名字太长，客户端里统一写成 前缀/模型。 */
function alias(channel: string): string {
  if (channel === 'workbuddy') return 'wb'
  if (channel === 'minimax') return 'mm'
  if (channel === 'zhima') return 'zm'
  return channel
}

interface ChannelRow {
  channel: string
  title: string
  prefix: string
  models: string[]
  modelsAvailable: boolean
}

const channelRows = computed<ChannelRow[]>(() =>
  visibleGatewayChannels(channels.value).map((item) => {
    const available = channelModelsState(item) === 'ok'
    return {
      channel: item.channel,
      title: item.title,
      prefix: alias(item.channel),
      modelsAvailable: available,
      models: available ? item.models.map((model) => `${alias(item.channel)}/${model}`) : [],
    }
  }),
)

const modelList = computed<string[]>(() => channelRows.value.flatMap((row) => row.models))

/** 代码示例优先使用当前可用模型；无可用模型时退回占位符，避免展示已下线的通道示例。 */
const sampleModel = computed(() => modelList.value[0] ?? '通道/模型')
const claudeModel = computed(
  () => modelList.value.find((model) => /claude/i.test(model)) ?? sampleModel.value,
)
const fastModel = computed(
  () =>
    modelList.value.find((model) => /(auto|flash|mini|small|haiku)/i.test(model)) ??
    sampleModel.value,
)
const bareModel = computed(() => {
  const value = sampleModel.value
  const index = value.indexOf('/')
  return index >= 0 ? value.slice(index + 1) : value
})

async function loadChannels() {
  if (loading.value) return
  loading.value = true
  channelsError.value = null
  try {
    const res = await getGatewayChannels()
    channels.value = res.channels
  } catch {
    channels.value = []
    channelsError.value = '通道状态读取失败，模型示例暂用占位符'
  } finally {
    loading.value = false
  }
}

/* ---------- 代码片段 ---------- */

const quickCurl = computed(() =>
  [
    `curl ${origin.value}/v1/chat/completions \\`,
    `  -H "Authorization: Bearer ${KEY_PLACEHOLDER}" \\`,
    '  -H "Content-Type: application/json" \\',
    `  -d '{"model":"${sampleModel.value}","messages":[{"role":"user","content":"你好"}],"stream":false}'`,
  ].join('\n'),
)

const claudePowershell = computed(() =>
  [
    '$env:ANTHROPIC_BASE_URL = "' + origin.value + '"',
    `$env:ANTHROPIC_AUTH_TOKEN = "${KEY_PLACEHOLDER}"`,
    `$env:ANTHROPIC_MODEL = "${claudeModel.value}"`,
    `$env:ANTHROPIC_SMALL_FAST_MODEL = "${fastModel.value}"`,
    'claude',
  ].join('\n'),
)

const claudeShell = computed(() =>
  [
    `export ANTHROPIC_BASE_URL="${origin.value}"`,
    `export ANTHROPIC_AUTH_TOKEN="${KEY_PLACEHOLDER}"`,
    `export ANTHROPIC_MODEL="${claudeModel.value}"`,
    `export ANTHROPIC_SMALL_FAST_MODEL="${fastModel.value}"`,
    'claude',
  ].join('\n'),
)

const codexToml = computed(() =>
  [
    '# ~/.codex/config.toml',
    `model = "${sampleModel.value}"`,
    'model_provider = "hub"',
    '',
    '[model_providers.hub]',
    'name = "AI Credits Hub"',
    `base_url = "${openaiBase.value}"`,
    'env_key = "OPENAI_API_KEY"',
    'wire_api = "chat"',
  ].join('\n'),
)

const codexEnv = computed(() =>
  [
    `OPENAI_BASE_URL=${openaiBase.value}`,
    `OPENAI_API_KEY=${KEY_PLACEHOLDER}`,
    '# 或 OPENAI_API_BASE，取决于具体工具',
  ].join('\n'),
)

const modelsCurl = computed(() =>
  [`curl ${openaiBase.value}/models \\`, `  -H "Authorization: Bearer ${KEY_PLACEHOLDER}"`].join('\n'),
)

const pythonSnippet = computed(() =>
  [
    'from openai import OpenAI',
    '',
    'client = OpenAI(',
    `    base_url="${openaiBase.value}",`,
    `    api_key="${KEY_PLACEHOLDER}",`,
    ')',
    '',
    'resp = client.chat.completions.create(',
    `    model="${sampleModel.value}",`,
    '    messages=[{"role": "user", "content": "你好"}],',
    ')',
    'print(resp.choices[0].message.content)',
  ].join('\n'),
)

const nodeSnippet = computed(() =>
  [
    "import OpenAI from 'openai'",
    '',
    'const client = new OpenAI({',
    `  baseURL: '${openaiBase.value}',`,
    `  apiKey: '${KEY_PLACEHOLDER}',`,
    '})',
    '',
    'const res = await client.chat.completions.create({',
    `  model: '${sampleModel.value}',`,
    "  messages: [{ role: 'user', content: '你好' }],",
    '})',
    'console.log(res.choices[0].message.content)',
  ].join('\n'),
)

const anthropicSnippet = computed(() =>
  [
    "import Anthropic from '@anthropic-ai/sdk'",
    '',
    'const client = new Anthropic({',
    `  baseURL: '${origin.value}',`,
    `  apiKey: '${KEY_PLACEHOLDER}',`,
    '})',
    '',
    'const msg = await client.messages.create({',
    `  model: '${claudeModel.value}',`,
    '  max_tokens: 512,',
    "  messages: [{ role: 'user', content: '你好' }],",
    '})',
    'console.log(msg.content)',
  ].join('\n'),
)

onMounted(loadChannels)
</script>

<template>
  <div class="page">
    <PageHeader
      title="接入指南"
      eyebrow="OpenAI / Anthropic 兼容"
    >
      <template #actions>
        <button class="btn btn--sm" type="button" :disabled="loading" @click="loadChannels">
          <AppIcon name="refresh" :size="15" :class="{ spin: loading }" />
          刷新模型
        </button>
      </template>
      <template #meta>
        <p class="setup-endpoint">
          <code class="mono">{{ origin }}</code>
          <span class="muted">· OpenAI 兼容再加</span>
          <code class="mono">/v1</code>
        </p>
      </template>
    </PageHeader>
    <GatewayNav />

    <!-- 1. 快速开始 -->
    <section class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">快速开始</h2>
          <p class="card-hint">
            在「API 网关」页新建一个密钥，把它填进客户端的 API Key；Base URL 填
            <code class="mono">{{ origin }}</code>。下面这条命令可以直接验证连通性。
          </p>
        </div>
      </div>

      <div class="snippet">
        <div class="snippet__head">
          <span class="snippet__title mono">curl · OpenAI 兼容</span>
          <CopyButton :text="quickCurl" small />
        </div>
        <pre class="snippet__body mono">{{ quickCurl }}</pre>
      </div>

      <div class="alert alert--info" role="note">
        <AppIcon name="info" :size="16" />
        <div class="alert__body">
          没有密钥时先去 <code class="mono">API 网关 → 新建密钥</code>。密钥原文只显示一次，服务端只保存哈希；
          一个密钥只能调用它绑定的通道，以及你自己登录过的账号。
        </div>
      </div>
    </section>

    <!-- 2. Claude Code -->
    <nav class="guide-switch" aria-label="接入指南">
      <button v-for="item in guides" :key="item" type="button" class="btn btn--sm"
        :class="{ 'btn--primary': guide === item }" :aria-pressed="guide === item"
        @click="guide = item">{{ item }}</button>
    </nav>
    <section v-if="guide === guides[0]" class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">Claude Code</h2>
          <p class="card-hint">
            用环境变量把它指向网关。<code class="mono">ANTHROPIC_BASE_URL</code> 只填到域名，
            客户端自己会拼 <code class="mono">/v1/messages</code>。
          </p>
        </div>
      </div>

      <div class="snippet">
        <div class="snippet__head">
          <span class="snippet__title mono">Windows · PowerShell</span>
          <CopyButton :text="claudePowershell" small />
        </div>
        <pre class="snippet__body mono">{{ claudePowershell }}</pre>
      </div>

      <div class="snippet">
        <div class="snippet__head">
          <span class="snippet__title mono">macOS / Linux · bash / zsh</span>
          <CopyButton :text="claudeShell" small />
        </div>
        <pre class="snippet__body mono">{{ claudeShell }}</pre>
      </div>

      <p class="field-hint">
        模型必须显式指定成网关支持的名称，例如 <code class="mono">{{ claudeModel }}</code>；
        省略通道前缀会得到 <code class="mono">model not found</code>。
        <code class="mono">ANTHROPIC_SMALL_FAST_MODEL</code> 用于后台的小请求，建议同样指定。
      </p>
    </section>

    <!-- 3. Codex CLI -->
    <section v-if="guide === guides[1]" class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">Codex CLI / OpenAI 兼容命令行工具</h2>
          <p class="card-hint">
            在配置文件里声明一个 provider，或者直接用环境变量覆盖官方域名。
          </p>
        </div>
      </div>

      <div class="snippet">
        <div class="snippet__head">
          <span class="snippet__title mono">~/.codex/config.toml</span>
          <CopyButton :text="codexToml" small />
        </div>
        <pre class="snippet__body mono">{{ codexToml }}</pre>
      </div>

      <div class="snippet">
        <div class="snippet__head">
          <span class="snippet__title mono">环境变量方式</span>
          <CopyButton :text="codexEnv" small />
        </div>
        <pre class="snippet__body mono">{{ codexEnv }}</pre>
      </div>

      <div class="snippet">
        <div class="snippet__head">
          <span class="snippet__title mono">验证 · 列出可用模型</span>
          <CopyButton :text="modelsCurl" small />
        </div>
        <pre class="snippet__body mono">{{ modelsCurl }}</pre>
      </div>
    </section>

    <!-- 4. 编辑器插件 -->
    <section v-if="guide === guides[2]" class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">Cursor / Cline / Roo Code / Continue</h2>
          <p class="card-hint">
            这些插件都选「OpenAI Compatible」模式，三项填写如下；自定义请求头保持默认即可。
          </p>
        </div>
      </div>

      <div class="kv">
        <span class="kv__key">Provider</span>
        <code class="mono kv__value">OpenAI Compatible</code>
      </div>
      <div class="kv">
        <span class="kv__key">Base URL</span>
        <code class="mono kv__value">{{ openaiBase }}</code>
        <CopyButton :text="openaiBase" small />
      </div>
      <div class="kv">
        <span class="kv__key">API Key</span>
        <code class="mono kv__value">{{ KEY_PLACEHOLDER }}</code>
      </div>
      <div class="kv">
        <span class="kv__key">Model</span>
        <code class="mono kv__value">{{ sampleModel }}</code>
        <span class="small muted">名称里带斜杠属于正常现象，不是路径</span>
      </div>

      <p class="field-hint">
        可用模型：
        <span v-for="model in modelList" :key="model" class="tag mono model-chip">{{ model }}</span>
      </p>
    </section>

    <!-- 5. 桌面 / 网页客户端 -->
    <section v-if="guide === guides[3]" class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">Cherry Studio / LobeChat / NextChat 等客户端</h2>
          <p class="card-hint">
            同样走 OpenAI 兼容接口，在「自定义服务商」里填两项基础配置即可。
          </p>
        </div>
      </div>

      <ul class="tips">
        <li>
          Base URL 填 <code class="mono">{{ openaiBase }}</code>；
          少数客户端会自动补 <code class="mono">/v1</code>，这种情况填
          <code class="mono">{{ origin }}</code>，不要重复。
        </li>
        <li>API Key 填新建的 <code class="mono">sk-hub-…</code> 密钥，不要填上游平台的账号密码。</li>
        <li>模型列表手动添加，格式为 <code class="mono">通道/模型</code>，例如 <code class="mono">{{ sampleModel }}</code>。</li>
        <li>遇到 401 时先确认客户端没有把 Key 再拼一次 <code class="mono">Bearer</code> 前缀。</li>
      </ul>
    </section>

    <!-- 6. SDK -->
    <section v-if="guide === guides[4]" class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">SDK 代码</h2>
          <p class="card-hint">
            官方 SDK 只改 <code class="mono">base_url</code> 与 <code class="mono">api_key</code> 两行即可。
          </p>
        </div>
      </div>

      <div class="snippet">
        <div class="snippet__head">
          <span class="snippet__title mono">Python · openai</span>
          <CopyButton :text="pythonSnippet" small />
        </div>
        <pre class="snippet__body mono">{{ pythonSnippet }}</pre>
      </div>

      <div class="snippet">
        <div class="snippet__head">
          <span class="snippet__title mono">Node · openai</span>
          <CopyButton :text="nodeSnippet" small />
        </div>
        <pre class="snippet__body mono">{{ nodeSnippet }}</pre>
      </div>

      <div class="snippet">
        <div class="snippet__head">
          <span class="snippet__title mono">Node · @anthropic-ai/sdk</span>
          <CopyButton :text="anthropicSnippet" small />
        </div>
        <pre class="snippet__body mono">{{ anthropicSnippet }}</pre>
      </div>

      <p class="field-hint">
        Anthropic SDK 的 <code class="mono">baseURL</code> 填到域名即可，SDK 自己拼
        <code class="mono">/v1/messages</code>。
      </p>
    </section>

    <!-- 7. 可用模型 -->
    <section v-if="guide === guides[5]" class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">可用模型</h2>
          <p class="card-hint">
            以下模型来自当前账号的通道状态；通道下没有登录账号时无法调用。
          </p>
        </div>
      </div>

      <p v-if="channelsError" class="small muted">{{ channelsError }}</p>

      <div v-if="channelRows.length === 0" class="model-models">
        <span class="small muted">{{ channelsError ?? '暂未获取到可用通道' }}</span>
      </div>

      <div v-else class="model-rows">
        <article v-for="row in channelRows" :key="row.channel" class="model-row">
          <div class="model-row__head">
            <span class="model-row__title">{{ row.title }}</span>
            <code class="mono model-row__prefix">{{ row.prefix }}/</code>
            <span v-if="!row.modelsAvailable" class="tag">暂无模型</span>
            <span class="spacer"></span>
            <span class="small muted">
              {{ row.modelsAvailable ? `${row.models.length} 个模型` : '暂未获取到模型列表' }}
            </span>
          </div>
          <div class="model-row__models">
            <span v-for="model in row.models" :key="model" class="tag mono">{{ model }}</span>
          </div>
        </article>
      </div>
    </section>

    <!-- 8. 常见问题 -->
    <section v-if="guide === guides[6]" class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">常见问题</h2>
          <p class="card-hint">按状态码定位，基本都是配置项对不上。</p>
        </div>
      </div>

      <ul class="faq">
        <li class="faq__item">
          <span class="faq__q">401 Unauthorized</span>
          <span class="faq__a">
            Key 拼错、被停用，或客户端重复加了 <code class="mono">Bearer</code>。到「API 网关」确认密钥状态。
          </span>
        </li>
        <li class="faq__item">
          <span class="faq__q">404 model not found</span>
          <span class="faq__a">
            模型名没带通道前缀。写成 <code class="mono">{{ sampleModel }}</code> 而不是 <code class="mono">{{ bareModel }}</code>。
          </span>
        </li>
        <li class="faq__item">
          <span class="faq__q">402 / 429</span>
          <span class="faq__a">
            402 多为上游账号余额不足，429 是上游限速或密钥自身的每分钟 / 每日上限。
          </span>
        </li>
        <li class="faq__item">
          <span class="faq__q">流式与非流式</span>
          <span class="faq__a">
            <code class="mono">"stream": true</code> 逐块返回，客户端需按 SSE 解析；
            命令行工具一般默认非流式，出错时先切成非流式排查。
          </span>
        </li>
        <li class="faq__item">
          <span class="faq__q">多用户与账号归属</span>
          <span class="faq__a">
            每个 Key 只能用它自己的账号，或管理员共享出来的账号；看不到通道通常是账号没登录。
          </span>
        </li>
      </ul>
    </section>

    <footer class="setup-savebar" role="region" aria-label="快速复制">
      <span class="small muted">Base URL <code class="mono">{{ origin }}</code></span>
      <span class="spacer"></span>
      <CopyButton :text="origin" label="复制 Base URL" small />
      <CopyButton :text="modelList.join('\n')" label="复制模型列表" small />
    </footer>
  </div>
</template>

<style scoped>
.snippet {
  margin-top: 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  overflow: hidden;
  background: var(--surface-raised);
}

.snippet__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 12px;
  border-bottom: 1px solid var(--border);
}

.snippet__title {
  font-size: 12px;
  color: var(--text-secondary);
}

.snippet__body {
  margin: 0;
  padding: 12px;
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
  color: var(--text);
}

.alert--info {
  margin-top: 14px;
  border-color: var(--accent);
  background: var(--accent-bg);
}

.kv {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 0;
  border-bottom: 1px dashed var(--border);
  min-width: 0;
}

.kv:last-of-type {
  border-bottom: 0;
}

.kv__key {
  flex: none;
  width: 92px;
  color: var(--muted);
  font-size: 12px;
}

.kv__value {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}

.model-chip {
  margin-right: 6px;
}

.tips {
  margin: 0;
  padding-left: 18px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 13px;
  line-height: 20px;
  color: var(--text-secondary);
}

.model-rows {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.model-row {
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  padding: 12px 14px;
  background: var(--surface-raised);
}

.model-row__head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.model-row__title {
  font-size: 14px;
  font-weight: 600;
}

.model-row__prefix {
  color: var(--text-secondary);
}

.model-row__models {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 10px;
}

.model-models {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 4px;
}

.faq {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.faq__item {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-raised);
}

.faq__q {
  font-size: 13px;
  font-weight: 600;
}

.faq__a {
  font-size: 13px;
  line-height: 20px;
  color: var(--text-secondary);
}
.setup-endpoint {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-top: 6px;
  color: var(--muted);
  font-size: 12px;
}

.setup-endpoint code {
  padding: 1px 5px;
  border: 1px solid var(--border);
  border-radius: 4px;
  background: var(--surface-raised);
  color: var(--text-secondary);
}

.setup-savebar {
  position: sticky;
  bottom: 12px;
  z-index: 5;
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 10px 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: color-mix(in srgb, var(--surface) 92%, transparent);
  backdrop-filter: blur(8px);
  box-shadow: var(--shadow-float);
}

.setup-savebar .spacer {
  flex: 1 1 auto;
}

@media (max-width: 767px) {
  .setup-savebar {
    bottom: 8px;
  }

  .setup-savebar .spacer {
    display: none;
  }

  .setup-savebar .copy-btn {
    flex: 1 1 auto;
  }
}

</style>
