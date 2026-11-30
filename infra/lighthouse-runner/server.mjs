import http from 'node:http'
import { spawn } from 'node:child_process'

const token = process.env.RUNNER_TOKEN
const cli = '/runner/node_modules/lighthouse/cli/index.js'
const categoriesAllowed = new Set(['performance', 'accessibility', 'best-practices', 'seo'])

http.createServer((req, res) => {
  if (req.method !== 'POST' || req.url !== '/audit' || !token || req.headers.authorization !== `Bearer ${token}`) {
    res.writeHead(404).end()
    return
  }
  let body = ''
  req.on('data', (chunk) => { body += chunk; if (body.length > 8192) req.destroy() })
  req.on('end', () => {
    let input
    try { input = JSON.parse(body) } catch { res.writeHead(400).end('Invalid JSON'); return }
    let parsed
    try { parsed = new URL(input.url) } catch { res.writeHead(400).end('Invalid URL'); return }
    if (!['http:', 'https:'].includes(parsed.protocol) || parsed.username || parsed.password || !['mobile', 'desktop'].includes(input.profile) || !Array.isArray(input.categories) || input.categories.some((c) => !categoriesAllowed.has(c))) {
      res.writeHead(400).end('Invalid audit parameters'); return
    }
    const args = [cli, input.url, '--output=json', '--output-path=stdout', '--quiet', '--max-wait-for-load=45000', `--only-categories=${input.categories.join(',')}`,
      `--chrome-flags=--headless=new --no-sandbox --disable-dev-shm-usage --disable-gpu --renderer-process-limit=4 --proxy-server=http://egress-proxy:4750 --proxy-bypass-list=<-loopback>`]
    if (input.profile === 'desktop') args.push('--form-factor=desktop', '--screenEmulation.disabled=true', '--throttling-method=provided')
    const child = spawn('node', args, { cwd: '/runner', env: { ...process.env, CHROME_PATH: '/usr/bin/chromium', HTTP_PROXY: 'http://egress-proxy:4750', HTTPS_PROXY: 'http://egress-proxy:4750', NO_PROXY: '' }, stdio: ['ignore', 'pipe', 'pipe'] })
    let output = ''
    let stderr = ''
    child.stdout.on('data', (chunk) => { output += chunk; if (output.length > 25 * 1024 * 1024) child.kill('SIGKILL') })
    child.stderr.on('data', (chunk) => { stderr += chunk.toString().slice(-8000) })
    const timeout = setTimeout(() => child.kill('SIGKILL'), 180000)
    child.on('error', (error) => {
      clearTimeout(timeout)
      console.error('lighthouse_spawn_failed', error.code)
      if (!res.headersSent) res.writeHead(503, { 'content-type': 'application/json' }).end(JSON.stringify({ detail: 'Browser process could not be started' }))
    })
    child.on('close', (code) => {
      clearTimeout(timeout)
      if (code !== 0) {
        console.error('lighthouse_run_failed', { code, detail: stderr.slice(-1000) })
        res.writeHead(502, { 'content-type': 'application/json' }).end(JSON.stringify({ detail: stderr.slice(-1000) }))
        return
      }
      try { JSON.parse(output) } catch { res.writeHead(502).end('Lighthouse returned an invalid report'); return }
      res.writeHead(200, { 'content-type': 'application/json' }).end(output)
    })
  })
}).listen(8080, '0.0.0.0')
