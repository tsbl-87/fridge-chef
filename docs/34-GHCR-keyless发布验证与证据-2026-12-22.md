# GHCR + GitHub OIDC keyless 发布签名：验证与证据（2026-12-22）

## 结论

FridgeChef 的已发布镜像现在具有**可公开验证的 Sigstore keyless 签名**：签名身份不再依赖本地自持公钥或一次性私钥，而是由 GitHub Actions 的 OIDC 身份签发临时证书，并写入公开透明日志。签名对象是 GHCR 中不可变的镜像摘要：

```text
ghcr.io/tsbl-87/fridge-chef@sha256:6903f586ab133e90671e610c0fc24afe96f590d7f66f44510136248a01490c8b
```

- 成功运行：[Release image to GHCR with keyless signature · run 51030664237](https://github.com/tsbl-87/fridge-chef/actions/runs/51030664237)（`workflow_dispatch`，ref `main`，source commit `7817126b9f065714d9c85a740bdec3b265444ba9`，status/conclusion `completed/success`）。
- Job：`Build, push and sign image`，id `157553595286`，真实 GitHub-hosted runner `GitHub Actions 1000001123`。步骤 1–9 与全部 post steps 均为 success，包含构建推送、安装 cosign v3.1.7、keyless 签名、按工作流身份验证。
- 公开可访问：匿名 GHCR token 获取返回 200，匿名 manifest GET 返回 200，`Docker-Content-Digest` 等于上述摘要。仓库 `https://github.com/tsbl-87/fridge-chef` 已按用户选择路线 1 改为 public；未改账单、未绑卡、未产生额外付费 runner 用量。
- 完整机器可读证据：`evaluation/results/release-signing-evidence-2026-12-22.json`。

## 为什么走通：额度 vs 签名身份

用户账单截图显示 GitHub 免费版 `tsbl-87` 的当前计量用量 $12.00 = 包含额度 $12.00，下笔付款 $0、顶级仓库 Workbuddy-Vuln-plugin $11.99；私有仓 hosted runner 因此被拦截，并非代码或工作流失败。用户明确选择「1（改公开仓库）」后：

1. GitHub 仓库由 private 改为 public；账单未动。公开仓的标准 hosted runner 不消耗私有仓包含额度，release workflow 在 `2026-12-22T10:08:12Z` 首次实际启动。
2. 第一次 public 运行（run 51030172485，commit f5f3a30）中构建并推送**成功**，但旧 `sigstore/cosign-installer v3.10.1` 的安装脚本仍试图下载 Cosign v2 时代的 `cosign-linux-amd64.sig`，Cosign v3.1.7 已改为发布 `cosign-linux-amd64.sigstore.json`，于是 curl 404（exit 22）。这不是签名/身份失败，因为签名步骤尚未执行。
3. 将安装 action 升级并钉到 `sigstore/cosign-installer@881c63bd87e38389154debd8331404ce7ca8a3ab`（v4.1.4，支持 Cosign v3 bundle），保留 `cosign-release: v3.1.7`，commit `7817126`。重新 dispatch 得 run 51030664237 全绿。
4. **注意**：第一次失败运行留下了 GHCR tag `sha-f5f3a306...` 对应未签名摘要 `sha256:120f96...`，它不是发布版本。本文与验证命令只认可已签名摘要 `sha256:6903f586...`。

## 签名证明了什么

证书信息来自从 GHCR 下载的原始 bundle（`evaluation/results/release-signing/keyless-signature.bundle.json`，SHA-256 `9bf4b813...008822`），不是手工拼出的元数据：

| 字段 | 值 |
|---|---|
| Bundle media type | `application/vnd.dev.sigstore.bundle.v0.3+json` |
| 证书颁发者 | `CN=sigstore-intermediate, O=sigstore.dev` |
| 证书 SAN URI | `https://github.com/tsbl-87/fridge-chef/.github/workflows/release.yml@refs/heads/main` |
| 证书有效期（UTC） | 2026-12-22 10:11:44 → 10:21:44，Short-lived ephemeral cert |
| 证书序列号 | `4C4BC60A6E72AAB7ED84E638F2E0A870B8BADF9E` |
| 透明日志 | `rekor.sigstore.dev`，integratedTime 2026-12-22 10:11:44 UTC，checkpoint tree size 197169677，inclusion proof logIndex 197169614 |
| 签名内容绑定 | DSSe in-toto payload 内 subject.sha256 = `6903f586...90c8b`，与镜像 index digest 一致 |
| OCI 签名附件 | `ghcr.io/tsbl-87/fridge-chef@sha256:9ab0f727...278ca` 下的 `sha256:f90f085a...d1aa`（OCI referrer，`cosign tree` 可查） |

这证明：**该 GHCR 镜像摘要由拥有 `tsbl-87/fridge-chef` 仓库 `release.yml` 工作流在 `main` 上的 GitHub OIDC 身份签发证书并签名，签名存在于注册表且可验证透明日志包含性**。验证策略同时 pin 证书身份与 issuer，而不是只看"存在某个签名"。

## 第三方独立验证（推荐直接复制）

使用 Cosign v3.1.7（本机 Windows 二进制已验证；v3 支持该 bundle 格式）：

```bash
cosign verify \
  ghcr.io/tsbl-87/fridge-chef@sha256:6903f586ab133e90671e610c0fc24afe96f590d7f66f44510136248a01490c8b \
  --certificate-identity 'https://github.com/tsbl-87/fridge-chef/.github/workflows/release.yml@refs/heads/main' \
  --certificate-oidc-issuer 'https://token.actions.githubusercontent.com'
```

本机在 Actions 之外独立运行结果：退出码 0；输出 digest 与镜像 digest 一致；检查通过「cosign claims validated」「transparency log existence verified offline」「code-signing certificate verified using trusted CA certificates」。原始输出归档于 `evaluation/results/release-signing/independent-cosign-verify.stdout.json` 与 `.stderr.txt`。验证使用干净的可写用户目录获取 Sigstore TUF trusted root，不依赖之前的一次性本地 ECDSA 公钥。

**必须 pin digest。** 标签可变：`sha-7817126b...` 是这次源 tag；`sha-f5f3a306...` 是首次安装失败的未签名中间产物，应忽略；`latest` 不是受验证的引用。若将来通过 `v*` tag 触发，工作流会按 `refs/tags/<tag>` 身份签名，验证时 certificate identity 必须改为对应 tag ref；不要把 tag 触发签出的证书错配 `refs/heads/main` 来验。

## 如何重新发布（维护者）

GitHub 仓库 `Actions` → `Release image to GHCR with keyless signature` → `Run workflow`，选 `main`。或推 `v*` tag。工作流会构建 linux/amd64，推送 `ghcr.io/tsbl-87/fridge-chef:sha-<git sha>`，自动以 job 的 `id-token` 获取 GitHub OIDC 身份，`cosign sign --yes` 签 `IMAGE@DIGEST`，再用精确 certificate identity 与 issuer 自检。权限只给 `contents: read`/`packages: write`/`id-token: write`；全部 action 钉 commit SHA。

## 边界与遗留

- 这是**发布于公开仓库的 GitHub Actions OIDC 身份**，不是组织长期密钥、不是第三方审计背书、不是所有未来提交的免审通行证。仓库分支保护/必需评审未在本次记录中配置或验证；验证者 pin digest + workload identity 是可靠边界。
- Node.js 20 deprecation warning 仍由较旧的 checkout v4.4.0 / docker action majors 触发（都强制跑在 Node24 上，步骤全部成功）；后续可升级版本。它们不是签名失败。
- 镜像 OS 包扫描的结果与口径限定见 docs/32 §5.4：同一 Trivy 快照 `--pkg-types os` 88→0；默认全包扫描另有 1 条 setuptools 元数据 finding。签名不会替代漏洞管理。
- 旧的 `evaluation/results/signing/` 是一次性本地 ECDSA key 对旧 Debian tar 的 blob 签名，保留仅作历史，**不是本次 GHCR 发布签名**。本文件与 `evaluation/results/release-signing/` 才是当前发布的签名证据。
- Actions 账单阻塞历史见 docs/32 §5.5 与 `evaluation/results/release-workflow-attempt-2026-12-22.json`；其 `status=blocked` 反映当时私有仓/未授权公开的状态，已由本文件成功结果取代。
