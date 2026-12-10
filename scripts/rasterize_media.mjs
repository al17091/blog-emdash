#!/usr/bin/env node
/**
 * Rasterize all engineering SVGs (21 diagrams + 16 thumbnail covers) to PNG
 * and normalize the 4 AI hero JPGs into uploads/generated/, writing manifest.json.
 *
 * Output lives strictly inside gitignored/dockerignored uploads/generated/ so
 * zero article image assets are baked into git or the container image.
 */

import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(__dirname, "..");

const require = createRequire(import.meta.url);
let sharp;
try {
	sharp = require("sharp");
} catch {
	sharp = require(resolve(ROOT, "node_modules/.pnpm/node_modules/sharp"));
}

const SVG_DIAG_DIR = resolve(ROOT, "uploads/svg-staging/diagrams");
const SVG_THUMB_DIR = resolve(ROOT, "uploads/svg-staging/thumbnails");
const OUT_DIR = resolve(ROOT, "uploads/generated");

const DEFAULT_HERO_DIRS = [
	resolve(ROOT, "uploads/heroes"),
	"/home/dapt/.gemini/antigravity-cli/brain/a9397967-5a7a-4d79-b306-5b094f145bd8",
];

const AI_HERO_MAP = [
	{
		slug: "homelab-k3s-audit-hardening-zero-downtime",
		srcName: "homelab_k3s_audit_hardening_1796828641946.jpg",
		alt: "4-Node Heterogeneous Homelab Kubernetes Cluster Audit and Hardening",
	},
	{
		slug: "defense-in-depth-waf-ips-architecture",
		srcName: "defense_in_depth_waf_ips_1796828635739.jpg",
		alt: "Defense-in-Depth WAF and IPS Security Architecture",
	},
	{
		slug: "k3s-cpu-slm-deepseek-vs-qwen25-gemini-flash-lite-cost-balance",
		srcName: "k3s_cpu_slm_qwen25_1796828643577.jpg",
		alt: "CPU-Only Small Language Model Inference vs Cloud Flash Tier on k3s",
	},
	{
		slug: "stop-invalidating-cdn-caches-on-deploy",
		srcName: "stop_invalidating_cdn_caches_1796828644033.jpg",
		alt: "Decoupling Static Assets from SSR HTML Without Wildcard CDN Purges",
	},
];

const CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";

function deterministicId(storageKey) {
	const digest = createHash("sha256").update(storageKey).digest();
	let suffix = "";
	for (let i = 0; i < 21; i++) {
		suffix += CROCKFORD[digest[i] % 32];
	}
	return `01ENG${suffix}`;
}

function findHeroFile(srcName) {
	for (const dir of DEFAULT_HERO_DIRS) {
		const candidate = join(dir, srcName);
		if (existsSync(candidate)) return candidate;
	}
	throw new Error(`Missing AI hero image ${srcName} in ${DEFAULT_HERO_DIRS.join(", ")}`);
}

async function main() {
	rmSync(OUT_DIR, { recursive: true, force: true });
	mkdirSync(OUT_DIR, { recursive: true });

	const items = [];
	const thumbnailsBySlug = {};

	// 1. Rasterize 21 engineering inline diagrams (density 144 -> ~1920px wide)
	const diagFiles = readdirSync(SVG_DIAG_DIR).filter((f) => f.endsWith(".svg")).sort();
	for (const f of diagFiles) {
		const storageKey = f.replace(/\.svg$/, ".png");
		const svgBuf = readFileSync(join(SVG_DIAG_DIR, f));
		const { data, info } = await sharp(svgBuf, { density: 144 })
			.png({ compressionLevel: 9 })
			.toBuffer({ resolveWithObject: true });

		writeFileSync(join(OUT_DIR, storageKey), data);
		const contentHash = createHash("sha256").update(data).digest("hex");
		items.push({
			id: deterministicId(storageKey),
			kind: "diagram",
			filename: storageKey,
			storageKey,
			mimeType: "image/png",
			size: data.length,
			width: info.width,
			height: info.height,
			alt: storageKey.replace(/^diag-/, "").replace(/\.png$/, "").replace(/-/g, " "),
			contentHash,
		});
	}

	// 2. Rasterize 16 bespoke thumbnail SVGs -> exact 1280x800 PNG
	const thumbFiles = readdirSync(SVG_THUMB_DIR).filter((f) => f.endsWith(".svg")).sort();
	for (const f of thumbFiles) {
		const storageKey = f.replace(/\.svg$/, ".png");
		const slug = storageKey.replace(/^thumb-/, "").replace(/\.png$/, "");
		const svgBuf = readFileSync(join(SVG_THUMB_DIR, f));
		const { data, info } = await sharp(svgBuf, { density: 144 })
			.resize(1280, 800, { fit: "cover" })
			.png({ compressionLevel: 9 })
			.toBuffer({ resolveWithObject: true });

		writeFileSync(join(OUT_DIR, storageKey), data);
		const contentHash = createHash("sha256").update(data).digest("hex");
		const entry = {
			id: deterministicId(storageKey),
			kind: "thumbnail",
			slug,
			filename: storageKey,
			storageKey,
			mimeType: "image/png",
			size: data.length,
			width: info.width,
			height: info.height,
			alt: slug.replace(/-/g, " "),
			contentHash,
		};
		items.push(entry);
		thumbnailsBySlug[slug] = entry;
	}

	// 3. Normalize 4 AI hero JPGs -> exact 1280x800 JPEG
	for (const hero of AI_HERO_MAP) {
		const srcPath = findHeroFile(hero.srcName);
		const storageKey = `thumb-${hero.slug}.jpg`;
		const { data, info } = await sharp(srcPath)
			.resize(1280, 800, { fit: "cover", position: "centre" })
			.jpeg({ quality: 88, mozjpeg: true })
			.toBuffer({ resolveWithObject: true });

		writeFileSync(join(OUT_DIR, storageKey), data);
		const contentHash = createHash("sha256").update(data).digest("hex");
		const entry = {
			id: deterministicId(storageKey),
			kind: "thumbnail",
			slug: hero.slug,
			filename: storageKey,
			storageKey,
			mimeType: "image/jpeg",
			size: data.length,
			width: info.width,
			height: info.height,
			alt: hero.alt,
			contentHash,
		};
		items.push(entry);
		thumbnailsBySlug[hero.slug] = entry;
	}

	const manifest = {
		generatedAt: new Date().toISOString(),
		totalItems: items.length,
		thumbnailCount: Object.keys(thumbnailsBySlug).length,
		thumbnailsBySlug,
		items,
	};
	writeFileSync(join(OUT_DIR, "manifest.json"), JSON.stringify(manifest, null, 2));
	console.log(`Rasterized ${items.length} assets (${Object.keys(thumbnailsBySlug).length} thumbnails, ${diagFiles.length} diagrams) into ${OUT_DIR}`);
}

await main();
