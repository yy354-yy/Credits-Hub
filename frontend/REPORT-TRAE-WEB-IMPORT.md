# TRAE CN 网页 session 导入文案与面板（项 56）

日期：2026-12-21

## 改动文件

- `frontend/src/utils/importCopy.ts`
  - `trae_cn` 标签改为「TRAE 网页登录态（Cookie 或 Cloud-IDE-JWT）」。
  - 占位与说明补充网页取法：打开 https://www.trae.cn/agent 并登录 → F12 → Network → 任意 `trae.cn` 请求 → Request Headers 复制 `Cookie:` 整行（推荐），或复制 `Authorization: Cloud-IDE-JWT …` / `x-cloudide-token` 的值；保留桌面端 `storage.json` 整段粘贴。
- `frontend/src/components/accounts/AccountCreateDrawer.vue`
  - TRAE 导入面板去掉「仅文件」限制，恢复文本粘贴框，同时保留文件选择。
  - 面板标签/占位/说明统一使用 `importCopyFor('trae_cn')`，不再写死「TRAE 登录文件」和旧提示。
  - 登录方式名称由「客户端文件绑定」改为「网页 / 客户端登录态」。
  - TRAE 引导区改为网页登录态取法步骤，并保留桌面端 `storage.json` 路径说明。
- `frontend/src/components/accounts/ImportInput.vue`
  - 普通导入面板也支持拖入文件，保留文件选择按钮与粘贴文本域。
- `frontend/tests/importCopy.spec.ts`
  - 更新 TRAE 文案断言，覆盖网页 URL、F12、Network、Cookie、Cloud-IDE-JWT、x-cloudide-token 与 storage.json。
- `frontend/tests/loginPanels.spec.ts`
  - 更新 TRAE 面板测试：可粘贴、可上传文件，并展示网页取法提示。

## 验证结果

- `npm run test`：18 个测试文件、168 条用例全部通过。
- `npm run build`：`vue-tsc --noEmit -p tsconfig.app.json && vite build` 通过，产物已生成到 `frontend/dist`。

## 说明

- 后端 Cookie 解析、`GetUserToken` 换取 token 与真实联调由「额度后端」负责；前端整段原样提交，不解析凭据。
