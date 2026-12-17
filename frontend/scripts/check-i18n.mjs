#!/usr/bin/env node
/**
 * Automated i18n verification for Địa Số frontend:
 * 1. 100% VI/EN parity and non-empty strings across all UI_STRINGS keys
 * 2. Matching {placeholder} sets between vi and en
 * 3. Zero missing t("...") keys referenced across frontend/src/
 * 4. Blocklist check preventing spec IDs, raw Solidity identifiers, and banned crypto jargon
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");
const SRC_DIR = path.join(ROOT, "src");

const DICT_FILES = [
  { rel: "src/i18n/translations.ts", exportName: "BASE_UI_STRINGS" },
  { rel: "src/i18n/domains/common.ts", exportName: "COMMON_STRINGS" },
  { rel: "src/i18n/domains/trading.ts", exportName: "TRADING_STRINGS" },
  { rel: "src/i18n/domains/ops_gov.ts", exportName: "OPS_GOV_STRINGS" },
  { rel: "src/i18n/domains/compliance_admin.ts", exportName: "COMPLIANCE_ADMIN_STRINGS" },
];

const BLOCKLIST_PATTERNS = [
  { name: "spec-id", regex: /\bP[0-3](?:-\d{2})?\b/ },
  {
    name: "solidity-identifier",
    regex:
      /\b(?:DEFAULT_ADMIN_ROLE|ISSUER_ROLE|COMPLIANCE_ROLE|forcedTransfer|mintWithLock|AssetToken|OfferingEscrow|IdentityRegistry|DocumentRegistry|RiskAnchor|DividendDistributor|RedemptionVault|ValuationOracle|OrderSettlement|PropertyRecord|AssetGovernor|TimelockController|AdminMultisig|keccak256)\b/,
  },
  {
    name: "banned-jargon",
    regex: /\b(?:ONCHAINID|ERC-3643|EIP-712|Merkle|IPFS|Anvil|Besu\s+QBFT)\b/i,
  },
];

// Explicit allowlist ONLY for clearly labeled secondary technical-details keys if ever needed.
const TECHNICAL_DETAIL_ALLOWLIST = new Set([]);

function readStringLiteral(node) {
  if (!node) return null;
  if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
    return node.text;
  }
  return null;
}

function parseDictFile(filePath, targetVarName) {
  const sourceText = fs.readFileSync(filePath, "utf8");
  const sf = ts.createSourceFile(filePath, sourceText, ts.ScriptTarget.Latest, true);
  const entries = {};
  const duplicatesInFile = [];
  let foundVar = false;

  function visit(node) {
    if (
      ts.isVariableDeclaration(node) &&
      ts.isIdentifier(node.name) &&
      node.name.text === targetVarName &&
      node.initializer &&
      ts.isObjectLiteralExpression(node.initializer)
    ) {
      foundVar = true;
      for (const prop of node.initializer.properties) {
        if (!ts.isPropertyAssignment(prop)) continue;
        const key =
          ts.isStringLiteral(prop.name) || ts.isIdentifier(prop.name)
            ? prop.name.text
            : null;
        if (!key) continue;
        if (Object.prototype.hasOwnProperty.call(entries, key)) {
          duplicatesInFile.push(key);
        }
        let vi = null;
        let en = null;
        if (ts.isObjectLiteralExpression(prop.initializer)) {
          for (const inner of prop.initializer.properties) {
            if (!ts.isPropertyAssignment(inner)) continue;
            const innerName = ts.isIdentifier(inner.name) || ts.isStringLiteral(inner.name) ? inner.name.text : null;
            if (innerName === "vi") vi = readStringLiteral(inner.initializer);
            if (innerName === "en") en = readStringLiteral(inner.initializer);
          }
        }
        entries[key] = { vi, en, source: path.relative(ROOT, filePath) };
      }
    }
    ts.forEachChild(node, visit);
  }
  visit(sf);

  if (!foundVar) {
    throw new Error(`Could not find dictionary variable ${targetVarName} in ${filePath}`);
  }
  return { entries, duplicatesInFile };
}

function walkFiles(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      walkFiles(full, out);
    } else if (entry.isFile() && /\.(ts|tsx)$/.test(entry.name)) {
      out.push(full);
    }
  }
  return out;
}

const KEY_PROP_NAMES = new Set([
  "labelKey",
  "titleKey",
  "tKey",
  "whoKey",
  "dKey",
  "rKey",
  "canKey",
  "cannotKey",
]);

function collectReferencedKeys(filePath) {
  const sourceText = fs.readFileSync(filePath, "utf8");
  const sf = ts.createSourceFile(filePath, sourceText, ts.ScriptTarget.Latest, true);
  const refs = [];

  function visit(node) {
    if (
      ts.isCallExpression(node) &&
      ts.isIdentifier(node.expression) &&
      node.expression.text === "t" &&
      node.arguments.length >= 1
    ) {
      const key = readStringLiteral(node.arguments[0]);
      if (key !== null) {
        const { line } = sf.getLineAndCharacterOfPosition(node.getStart(sf));
        refs.push({ key, line: line + 1 });
      }
    } else if (ts.isPropertyAssignment(node)) {
      const propName = ts.isIdentifier(node.name) || ts.isStringLiteral(node.name) ? node.name.text : null;
      if (propName && KEY_PROP_NAMES.has(propName)) {
        const key = readStringLiteral(node.initializer);
        if (key !== null) {
          const { line } = sf.getLineAndCharacterOfPosition(node.getStart(sf));
          refs.push({ key, line: line + 1 });
        }
      }
    }
    ts.forEachChild(node, visit);
  }
  visit(sf);
  return refs;
}

function placeholdersOf(text) {
  return [...text.matchAll(/\{([a-zA-Z0-9_]+)\}/g)]
    .map((m) => m[1])
    .sort()
    .join(",");
}

function main() {
  const merged = {};
  const errors = [];

  for (const spec of DICT_FILES) {
    const full = path.join(ROOT, spec.rel);
    const { entries, duplicatesInFile } = parseDictFile(full, spec.exportName);
    for (const dup of duplicatesInFile) {
      errors.push(`[duplicate-key] ${spec.rel}: duplicate key "${dup}"`);
    }
    Object.assign(merged, entries);
  }

  const keys = Object.keys(merged);

  // 1. Parity, non-empty values, placeholder parity, and jargon blocklist
  for (const key of keys) {
    const { vi, en, source } = merged[key];
    if (typeof vi !== "string" || !vi.trim()) {
      errors.push(`[missing-vi] ${source}: key "${key}" has empty or missing vi value`);
    }
    if (typeof en !== "string" || !en.trim()) {
      errors.push(`[missing-en] ${source}: key "${key}" has empty or missing en value`);
    }
    if (typeof vi === "string" && typeof en === "string") {
      const pVi = placeholdersOf(vi);
      const pEn = placeholdersOf(en);
      if (pVi !== pEn) {
        errors.push(`[placeholder-mismatch] ${source}: key "${key}" vi={${pVi}} vs en={${pEn}}`);
      }
      if (!TECHNICAL_DETAIL_ALLOWLIST.has(key)) {
        for (const rule of BLOCKLIST_PATTERNS) {
          const mVi = vi.match(rule.regex);
          if (mVi) {
            errors.push(`[${rule.name}] ${source}: key "${key}" (vi) contains "${mVi[0]}"`);
          }
          const mEn = en.match(rule.regex);
          if (mEn) {
            errors.push(`[${rule.name}] ${source}: key "${key}" (en) contains "${mEn[0]}"`);
          }
        }
      }
    }
  }

  // 2. Scan all src/**/*.ts(x) for missing t("...") keys
  const srcFiles = walkFiles(SRC_DIR);
  let refCount = 0;
  for (const f of srcFiles) {
    const refs = collectReferencedKeys(f);
    for (const ref of refs) {
      refCount++;
      if (!Object.prototype.hasOwnProperty.call(merged, ref.key)) {
        errors.push(`[missing-key] ${path.relative(ROOT, f)}:${ref.line} references unknown key "${ref.key}"`);
      }
    }
  }

  if (errors.length > 0) {
    console.error(`i18n check FAILED with ${errors.length} error(s):`);
    for (const err of errors) {
      console.error(`  - ${err}`);
    }
    process.exit(1);
  }

  console.log(
    `i18n check PASSED: ${keys.length} merged keys across ${DICT_FILES.length} dictionaries, ${refCount} references verified, 0 parity/placeholder/jargon errors.`
  );
}

main();
