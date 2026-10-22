#!/usr/bin/env node
/**
 * Import getBible v2 translations into Marginalia.Translations.
 *
 *   node src/GitBible/import.mjs
 *   node src/GitBible/import.mjs --marginalia-root=../Marginalia
 *   node src/GitBible/import.mjs --rebuild-catalogs-only
 *   node src/GitBible/import.mjs --rewrite-raw-addresses
 *   node src/GitBible/import.mjs --apply-overrides
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '..', '..');
const SOURCE_NAME = 'GitBible';
const GETBIBLE_INDEX = 'https://api.getbible.net/v2/translations.json';
const GETBIBLE_TRANSLATION = (id) => `https://api.getbible.net/v2/${id}.json`;
const RAW_BASE = 'https://raw.githubusercontent.com/grinn/Marginalia.Translations/main';
const USER_AGENT = 'Marginalia.Translations-GitBible-import';
const CACHE_DIR = path.join(__dirname, '.cache');
const OVERRIDES_PATH = path.join(__dirname, 'license-overrides.json');
const MATCH_REPORT_PATH = path.join(__dirname, 'match-report.json');
const RESEARCH_QUEUE_PATH = path.join(__dirname, 'research-queue.json');

const LICENSED_DIR = path.join(REPO_ROOT, 'licensed');
const PENDING_DIR = path.join(REPO_ROOT, 'license-pending');
const LICENSED_SOURCE_DIR = path.join(LICENSED_DIR, SOURCE_NAME);
const PENDING_SOURCE_DIR = path.join(PENDING_DIR, SOURCE_NAME);

const args = parseArgs(process.argv.slice(2));
const MARGINALIA_ROOT = path.resolve(
  REPO_ROOT,
  args['marginalia-root'] || path.join('..', 'Marginalia')
);
const CONCURRENCY = Math.max(1, Number(args.concurrency ?? 4));
const REWRITE_RAW = Boolean(args['rewrite-raw-addresses']);
const REBUILD_ONLY = Boolean(args['rebuild-catalogs-only']);
const APPLY_OVERRIDES = Boolean(args['apply-overrides']) || !REBUILD_ONLY;

const APPARATUS_CLAIM_RE =
  /strong'?s?|n[uú]meros?\s+de\s+strong|morpholog|lemmat|pars(ed|ing)|apparatus|variant/i;

function parseArgs(argv) {
  const out = {};
  for (const arg of argv) {
    if (!arg.startsWith('--')) continue;
    const body = arg.slice(2);
    const eq = body.indexOf('=');
    if (eq === -1) out[body] = true;
    else out[body.slice(0, eq)] = body.slice(eq + 1);
  }
  return out;
}

async function main() {
  ensureDir(LICENSED_SOURCE_DIR);
  ensureDir(PENDING_SOURCE_DIR);
  ensureDir(CACHE_DIR);

  if (REBUILD_ONLY) {
    rebuildCatalogs();
    console.log('Rebuilt aggregate catalogs.');
    return;
  }

  console.log(`Marginalia root: ${MARGINALIA_ROOT}`);
  const { catalog, blocklist } = loadMarginalia();
  const overrides = loadOverrides();
  const index = await fetchJson(GETBIBLE_INDEX);
  const candidates = Object.entries(index).map(([id, meta]) => ({ id, ...meta }));

  const matchReport = { generatedOn: new Date().toISOString(), candidates: [] };
  const researchQueue = [];
  const toDownload = [];

  for (const meta of candidates) {
    const match = matchAgainstExisting(meta, catalog, blocklist);
    matchReport.candidates.push({
      id: meta.id,
      translation: meta.translation,
      lang: meta.lang,
      distribution_license: meta.distribution_license || '',
      ...match
    });

    if (match.idHit) {
      console.log(`Skip ${meta.id}: id already in ${match.idHit.where} as ${match.idHit.id}`);
      continue;
    }
    toDownload.push({ meta, match });
  }

  console.log(`Downloading ${toDownload.length} translations (concurrency ${CONCURRENCY})…`);
  const imported = await mapPool(toDownload, CONCURRENCY, async ({ meta, match }, index) => {
    process.stdout.write(`\r  [${index + 1}/${toDownload.length}] ${meta.id}`.padEnd(64));
    const raw = await loadGetbiblePayload(meta.id);
    const features = shouldScan(meta, raw)
      ? scanFeatures(raw)
      : { scanned: false, hasStrongs: false, hasLemmaMarkup: false, hasOsisResidue: false, sampleHits: [] };
    const label = buildLabel(meta, features);
    const bible = convertToMarginalia(raw, label);
    const licenseDecision = decideLicense(meta, features, overrides);
    return { meta, match, features, label, bible, licenseDecision };
  });
  process.stdout.write('\n');

  for (const item of imported) {
    const destRoot = item.licenseDecision.bucket === 'licensed' ? LICENSED_SOURCE_DIR : PENDING_SOURCE_DIR;
    const otherRoot = item.licenseDecision.bucket === 'licensed' ? PENDING_SOURCE_DIR : LICENSED_SOURCE_DIR;
    const destPath = path.join(destRoot, `${item.meta.id}.json`);
    const otherPath = path.join(otherRoot, `${item.meta.id}.json`);
    fs.writeFileSync(destPath, `${JSON.stringify(item.bible)}\n`);
    if (fs.existsSync(otherPath)) fs.unlinkSync(otherPath);

    const reportEntry = matchReport.candidates.find((c) => c.id === item.meta.id);
    if (reportEntry) {
      reportEntry.label = item.label;
      reportEntry.features = item.features;
      reportEntry.licenseDecision = item.licenseDecision;
      reportEntry.bucket = item.licenseDecision.bucket;
    }

    if (item.licenseDecision.needsResearch) {
      researchQueue.push({
        id: item.meta.id,
        translation: item.meta.translation,
        description: item.meta.description,
        lang: item.meta.lang,
        distribution_license: item.meta.distribution_license || '',
        distribution_about: item.meta.distribution_about || '',
        features: item.features,
        label: item.label,
        bucket: item.licenseDecision.bucket,
        reason: item.licenseDecision.reason
      });
    }
  }

  if (APPLY_OVERRIDES) {
    applyOverrideMoves(overrides, matchReport);
  }

  fs.writeFileSync(MATCH_REPORT_PATH, JSON.stringify(matchReport, null, 2));
  fs.writeFileSync(RESEARCH_QUEUE_PATH, JSON.stringify({ generatedOn: new Date().toISOString(), items: researchQueue }, null, 2));
  rebuildCatalogs();

  const licensedCount = fs.readdirSync(LICENSED_SOURCE_DIR).filter((n) => n.endsWith('.json')).length;
  const pendingCount = fs.readdirSync(PENDING_SOURCE_DIR).filter((n) => n.endsWith('.json')).length;
  console.log(`Wrote ${licensedCount} licensed and ${pendingCount} license-pending GitBible payloads.`);
  console.log(`Match report: ${path.relative(REPO_ROOT, MATCH_REPORT_PATH)}`);
  console.log(`Research queue (${researchQueue.length}): ${path.relative(REPO_ROOT, RESEARCH_QUEUE_PATH)}`);
}

function loadMarginalia() {
  const translationsPath = path.join(MARGINALIA_ROOT, 'public', 'data', 'translations.json');
  const blocklistPath = path.join(MARGINALIA_ROOT, 'scripts', 'translation-blocklist.json');
  if (!fs.existsSync(translationsPath)) {
    throw new Error(`Marginalia translations.json not found at ${translationsPath}`);
  }
  const catalog = JSON.parse(fs.readFileSync(translationsPath, 'utf8'));
  const blocklist = fs.existsSync(blocklistPath)
    ? JSON.parse(fs.readFileSync(blocklistPath, 'utf8'))
    : { blocklisted: {}, reasons: {} };
  return { catalog, blocklist };
}

function loadOverrides() {
  if (!fs.existsSync(OVERRIDES_PATH)) return { overrides: {} };
  return JSON.parse(fs.readFileSync(OVERRIDES_PATH, 'utf8'));
}

function matchAgainstExisting(meta, catalog, blocklist) {
  const idLower = String(meta.id).toLowerCase();
  const catalogEntries = catalog.translations ?? [];
  const blocklisted = blocklist.blocklisted ?? {};

  const catalogId = catalogEntries.find((entry) => String(entry.id).toLowerCase() === idLower);
  if (catalogId) {
    return { idHit: { id: catalogId.id, where: 'catalog', label: catalogId.label }, labelCandidates: [] };
  }

  const blockId = Object.keys(blocklisted).find((id) => id.toLowerCase() === idLower);
  if (blockId) {
    return { idHit: { id: blockId, where: 'blocklist', label: blocklisted[blockId] }, labelCandidates: [] };
  }

  const sourceLabels = [meta.translation, meta.description].filter(Boolean);
  const labelCandidates = [];

  for (const entry of catalogEntries) {
    const score = labelScore(sourceLabels, entry.label, meta.lang, entry.language);
    if (score >= 0.72) {
      labelCandidates.push({ id: entry.id, label: entry.label, language: entry.language, where: 'catalog', score: round4(score) });
    }
  }
  for (const [id, label] of Object.entries(blocklisted)) {
    const score = labelScore(sourceLabels, label, meta.lang, '');
    if (score >= 0.72) {
      labelCandidates.push({ id, label, where: 'blocklist', score: round4(score) });
    }
  }

  labelCandidates.sort((a, b) => b.score - a.score);
  return { idHit: null, labelCandidates: labelCandidates.slice(0, 5) };
}

function labelScore(sourceLabels, targetLabel, sourceLang, targetLang) {
  const target = normalizeLabel(targetLabel);
  if (!target) return 0;
  let best = 0;
  for (const source of sourceLabels) {
    const left = normalizeLabel(source);
    if (!left) continue;
    if (left === target) {
      best = Math.max(best, 1);
      continue;
    }
    const tokensLeft = new Set(left.split(' ').filter((t) => t.length > 2));
    const tokensRight = new Set(target.split(' ').filter((t) => t.length > 2));
    if (tokensLeft.size === 0 || tokensRight.size === 0) continue;
    let inter = 0;
    for (const token of tokensLeft) {
      if (tokensRight.has(token)) inter += 1;
    }
    const union = new Set([...tokensLeft, ...tokensRight]).size;
    let score = union === 0 ? 0 : inter / union;
    if (left.includes(target) || target.includes(left)) {
      score = Math.max(score, 0.85);
    }
    if (sourceLang && targetLang && String(sourceLang).toLowerCase() === String(targetLang).toLowerCase()) {
      score += 0.05;
    }
    best = Math.max(best, Math.min(score, 1));
  }
  return best;
}

function normalizeLabel(value) {
  return String(value || '')
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/\([^)]*\)/g, ' ')
    .replace(/\b(1[5-9]\d{2}|20\d{2})\b/g, ' ')
    .replace(/[^a-z0-9\s]/g, ' ')
    .replace(/\b(the|and|of|bible|version|translation|with|strongs|numbers)\b/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function shouldScan(meta, raw) {
  const blob = `${meta.translation || ''} ${meta.description || ''} ${meta.distribution_license || ''} ${meta.distribution_about || ''}`;
  if (APPARATUS_CLAIM_RE.test(blob)) return true;
  return !isClearlyLicensed(meta.distribution_license);
}

function scanFeatures(raw) {
  const sampleHits = [];
  let strongHits = 0;
  let hasLemmaMarkup = false;
  let hasOsisResidue = false;
  const strongRe = /strongs?:|\b[HG]\d{3,5}\b/i;
  const lemmaRe = /lemma\s*=/i;
  const osisRe = /<\/?w[\s>]|osisRef=/i;

  for (const book of raw.books ?? []) {
    for (const chapter of book.chapters ?? []) {
      for (const verse of chapter.verses ?? []) {
        const text = String(verse.text ?? '');
        if (strongRe.test(text)) {
          strongHits += 1;
          if (sampleHits.filter((s) => s.kind === 'strongs').length < 2) {
            sampleHits.push({ kind: 'strongs', ref: verse.name || `${book.name} ${chapter.chapter}:${verse.verse}`, excerpt: text.slice(0, 160) });
          }
        }
        if (!hasLemmaMarkup && lemmaRe.test(text)) {
          hasLemmaMarkup = true;
          sampleHits.push({ kind: 'lemma', ref: verse.name || `${book.name} ${chapter.chapter}:${verse.verse}`, excerpt: text.slice(0, 160) });
        }
        if (!hasOsisResidue && osisRe.test(text)) {
          hasOsisResidue = true;
          sampleHits.push({ kind: 'osis', ref: verse.name || `${book.name} ${chapter.chapter}:${verse.verse}`, excerpt: text.slice(0, 160) });
        }
      }
    }
  }
  return {
    scanned: true,
    hasStrongs: strongHits >= 20,
    strongHits,
    hasLemmaMarkup,
    hasOsisResidue,
    sampleHits: sampleHits.slice(0, 4)
  };
}

function buildLabel(meta, features) {
  const translation = String(meta.translation || meta.id).trim();
  const description = String(meta.description || '').trim();
  const generic = /^(new testament|gospels|bible|lithuanian|estonian|turkish|danish|korean|thai from kjv)$/i.test(translation);
  let label = generic && description && description.length > translation.length ? description : translation;
  label = label.replace(/\s+with\s+strong'?s?\s+numbers?/i, '');
  label = label.replace(/\s+con\s+n[uú]meros?\s+de\s+strong/i, '');
  if (!features.hasLemmaMarkup && !features.hasOsisResidue) {
    label = label.replace(/\s*parsed\s*$/i, '').trim();
  }
  if (features.hasStrongs && !/strong/i.test(label)) {
    label = `${label} with Strong's numbers`;
  }
  return label.trim();
}

function convertToMarginalia(raw, label) {
  return {
    translation: label,
    books: (raw.books ?? []).map((book) => ({
      name: String(book.name ?? ''),
      chapters: (book.chapters ?? []).map((chapter) => ({
        chapter: Number(chapter.chapter),
        verses: (chapter.verses ?? []).map((verse) => ({
          verse: Number(verse.verse),
          text: String(verse.text ?? '')
        }))
      }))
    }))
  };
}

function isClearlyLicensed(license) {
  const value = String(license || '').trim().toLowerCase();
  if (!value) return false;
  if (value === 'public domain') return true;
  if (value.includes('creative commons')) return true;
  if (value === 'gpl' || /\bgpl\b/.test(value)) return true;
  if (value === 'gfdl' || /\bgfdl\b/.test(value)) return true;
  if (value.includes('freely distributable')) return true;
  return false;
}

function decideLicense(meta, features, overrides) {
  const override = overrides.overrides?.[meta.id];
  if (override) {
    return {
      bucket: override.bucket,
      reason: override.reason || 'license-overrides.json',
      effectiveLicense: override.effectiveLicense || '',
      needsResearch: false,
      fromOverride: true
    };
  }

  if (isClearlyLicensed(meta.distribution_license)) {
    return {
      bucket: 'licensed',
      reason: `clear license: ${meta.distribution_license}`,
      effectiveLicense: meta.distribution_license,
      needsResearch: false,
      fromOverride: false
    };
  }

  return {
    bucket: 'license-pending',
    reason: meta.distribution_license
      ? `ambiguous/restricted: ${meta.distribution_license}`
      : 'blank distribution_license',
    effectiveLicense: meta.distribution_license || '',
    needsResearch: true,
    fromOverride: false
  };
}

function applyOverrideMoves(overrides, matchReport) {
  for (const [id, override] of Object.entries(overrides.overrides ?? {})) {
    const licensedPath = path.join(LICENSED_SOURCE_DIR, `${id}.json`);
    const pendingPath = path.join(PENDING_SOURCE_DIR, `${id}.json`);
    const wantLicensed = override.bucket === 'licensed';
    const fromPath = wantLicensed ? pendingPath : licensedPath;
    const toPath = wantLicensed ? licensedPath : pendingPath;
    if (fs.existsSync(fromPath) && !fs.existsSync(toPath)) {
      fs.renameSync(fromPath, toPath);
    }
    const reportEntry = matchReport.candidates.find((c) => c.id === id);
    if (reportEntry) {
      reportEntry.bucket = override.bucket;
      reportEntry.licenseDecision = {
        bucket: override.bucket,
        reason: override.reason || 'license-overrides.json',
        effectiveLicense: override.effectiveLicense || '',
        needsResearch: false,
        fromOverride: true
      };
    }
  }
}

function rebuildCatalogs() {
  writeCatalog(LICENSED_DIR, 'Licensed');
  writeCatalog(PENDING_DIR, 'License Pending');
}

function writeCatalog(rootDir, name) {
  ensureDir(rootDir);
  const translations = [];
  const entries = fs.readdirSync(rootDir, { withFileTypes: true });
  for (const entry of entries) {
    if (!entry.isDirectory()) continue;
    const sourceDir = path.join(rootDir, entry.name);
    for (const file of fs.readdirSync(sourceDir)) {
      if (!file.toLowerCase().endsWith('.json')) continue;
      const id = file.replace(/\.json$/i, '');
      const payload = JSON.parse(fs.readFileSync(path.join(sourceDir, file), 'utf8'));
      const relativeAddress = `${entry.name}/${file}`;
      const address = REWRITE_RAW
        ? `${RAW_BASE}/${path.basename(rootDir)}/${relativeAddress.replace(/\\/g, '/')}`
        : relativeAddress.replace(/\\/g, '/');
      const matchMeta = loadMatchLang(id);
      translations.push({
        id,
        label: payload.translation || id,
        language: matchMeta,
        address
      });
    }
  }

  translations.sort((a, b) => a.label.localeCompare(b.label) || a.id.localeCompare(b.id));
  const catalog = {
    modifiedOn: new Date().toISOString(),
    translations
  };
  fs.writeFileSync(path.join(rootDir, 'translations.json'), `${JSON.stringify(catalog, null, 2)}\n`);
  fs.writeFileSync(
    path.join(rootDir, 'library.json'),
    `${JSON.stringify({ name, modifiedOn: catalog.modifiedOn, source: 'translations.json' }, null, 2)}\n`
  );
}

function loadMatchLang(id) {
  if (!fs.existsSync(MATCH_REPORT_PATH)) return '';
  try {
    const report = JSON.parse(fs.readFileSync(MATCH_REPORT_PATH, 'utf8'));
    const entry = (report.candidates ?? []).find((c) => c.id === id);
    return entry?.lang || '';
  } catch {
    return '';
  }
}

async function loadGetbiblePayload(id) {
  const cachePath = path.join(CACHE_DIR, `${id}.json`);
  if (fs.existsSync(cachePath)) {
    return JSON.parse(fs.readFileSync(cachePath, 'utf8'));
  }
  const raw = await fetchJson(GETBIBLE_TRANSLATION(id));
  fs.writeFileSync(cachePath, JSON.stringify(raw));
  return raw;
}

async function fetchJson(url) {
  const res = await fetch(url, { headers: { 'User-Agent': USER_AGENT, Accept: 'application/json' } });
  if (!res.ok) {
    throw new Error(`Failed to fetch ${url}: ${res.status} ${res.statusText}`);
  }
  return res.json();
}

function ensureDir(dir) {
  fs.mkdirSync(dir, { recursive: true });
}

function round4(value) {
  return Math.round(value * 10000) / 10000;
}

async function mapPool(items, concurrency, worker) {
  const results = new Array(items.length);
  let next = 0;
  async function run() {
    while (next < items.length) {
      const index = next;
      next += 1;
      results[index] = await worker(items[index], index);
    }
  }
  await Promise.all(Array.from({ length: Math.min(concurrency, items.length) }, () => run()));
  return results;
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
