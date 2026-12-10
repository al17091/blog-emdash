import { readFile, mkdir } from "node:fs/promises";
import { resolve } from "node:path";

import { Kysely, sql } from "kysely";

import { runMigrations } from "emdash/db";
import { createDialect as createPostgresDialect } from "emdash/db/postgres";
import { createDialect as createSqliteDialect } from "emdash/db/sqlite";
import { applySeed, validateSeed } from "emdash/seed";
import { LocalStorage } from "emdash/storage/local";
import { createStorage as createS3Storage } from "emdash/storage/s3";

function parseArgs(argv) {
	const args = {
		seedPath: null,
		onConflict: "update",
		includeContent: true,
		uploadsDir: "./uploads",
		mediaBaseUrl: "/_emdash/api/media/file",
		skipMediaDownload: false,
	};

	for (let i = 0; i < argv.length; i++) {
		const token = argv[i];
		if (!token) continue;

		if (token === "--seed" && argv[i + 1]) {
			args.seedPath = argv[++i];
			continue;
		}
		if (token === "--on-conflict" && argv[i + 1]) {
			args.onConflict = argv[++i];
			continue;
		}
		if (token === "--no-content") {
			args.includeContent = false;
			continue;
		}
		if (token === "--uploads-dir" && argv[i + 1]) {
			args.uploadsDir = argv[++i];
			continue;
		}
		if (token === "--media-base-url" && argv[i + 1]) {
			args.mediaBaseUrl = argv[++i];
			continue;
		}
		if (token === "--skip-media-download") {
			args.skipMediaDownload = true;
			continue;
		}
	}

	return args;
}

async function resolveSeedPath(explicitSeedPath) {
	if (explicitSeedPath) return resolve(process.cwd(), explicitSeedPath);

	const pkgPath = resolve(process.cwd(), "package.json");
	try {
		const pkg = JSON.parse(await readFile(pkgPath, "utf-8"));
		if (pkg?.emdash?.seed) return resolve(process.cwd(), pkg.emdash.seed);
	} catch {
		// ignore
	}

	return resolve(process.cwd(), "seed/seed.json");
}

async function main() {
	const args = parseArgs(process.argv.slice(2));
	const dbEngine = (process.env.EMDASH_DB ?? "sqlite").toLowerCase();
	const onConflict = args.onConflict;

	if (!["skip", "update", "error"].includes(onConflict)) {
		console.error(`Invalid --on-conflict value: ${onConflict}`);
		console.log("Use: skip, update, or error");
		process.exit(1);
	}

	const seedPath = await resolveSeedPath(args.seedPath);
	console.log(`Seed file: ${seedPath}`);

	console.log("Loading seed file...");
	const seed = JSON.parse(await readFile(seedPath, "utf-8"));
	console.log("Loaded");

	console.log("Validating seed file...");
	const validation = validateSeed(seed);
	if (!validation.valid) {
		console.error("Seed file is invalid");
		for (const err of validation.errors) console.error(err);
		process.exit(1);
	}
	console.log("Seed file is valid");

	const storageEngine = (process.env.EMDASH_STORAGE ?? "local").toLowerCase();
	let storage;
	if (storageEngine === "s3") {
		storage = createS3Storage({});
	} else {
		const uploadsDir = resolve(process.cwd(), args.uploadsDir);
		await mkdir(uploadsDir, { recursive: true });
		storage = new LocalStorage({ directory: uploadsDir, baseUrl: args.mediaBaseUrl });
	}

	let dialect;
	if (dbEngine === "postgres" || dbEngine === "pg") {
		dialect = createPostgresDialect({ connectionString: process.env.DATABASE_URL });
		console.log("Database: postgres (via env DATABASE_URL / PG*)");
	} else {
		const sqliteUrl = process.env.EMDASH_DATABASE_URL ?? "file:./data.db";
		dialect = createSqliteDialect({ url: sqliteUrl });
		console.log(`Database: sqlite (${sqliteUrl})`);
	}

	const db = new Kysely({
		dialect,
	});

	try {
		console.log("Running migrations...");
		const { applied } = await runMigrations(db);
		if (applied.length > 0) {
			console.log(`Applied ${applied.length} migrations`);
		} else {
			console.log("Database up to date");
		}

		// Ensure posts.content field is migrated from legacy portableText (JSON) to text (TEXT) if table already exists
		try {
			await sql`
				UPDATE _emdash_fields
				SET type = 'text', column_type = 'TEXT', label = 'Content (Markdown)', options = '{"rows":25}'
				WHERE slug = 'content'
				AND collection_id IN (SELECT id FROM _emdash_collections WHERE slug = 'posts');
			`.execute(db);
			if (dbEngine === "postgres" || dbEngine === "pg") {
				await sql`
					ALTER TABLE ec_posts ALTER COLUMN content TYPE TEXT USING content::text;
				`.execute(db);
			}
		} catch {
			// Ignore if _emdash_fields or ec_posts does not exist yet (initial bootstrap)
		}

		console.log("Applying seed...");
		const result = await applySeed(db, seed, {
			includeContent: args.includeContent,
			onConflict,
			storage,
			skipMediaDownload: args.skipMediaDownload,
		});

		console.log("Done!");
		console.log(
			`Collections: ${result.collections.created} created, ${result.collections.skipped} skipped, ${result.collections.updated} updated`,
		);
		console.log(
			`Fields: ${result.fields.created} created, ${result.fields.skipped} skipped, ${result.fields.updated} updated`,
		);
		console.log(
			`Content: ${result.content.created} created, ${result.content.skipped} skipped, ${result.content.updated} updated`,
		);

		// Clear stale draft_revision_id / live_revision_id on draft posts when updating from seed
		// so the Admin UI and publish action read the freshly seeded Markdown column directly.
		if (onConflict === "update") {
			try {
				await sql`
					UPDATE ec_posts
					SET draft_revision_id = NULL, live_revision_id = NULL
					WHERE status = 'draft';
				`.execute(db);
			} catch (e) {
				console.warn("Draft revision cleanup skipped:", e?.message);
			}
		}

		// Synchronize _emdash_seo table with post titles and excerpts for the Admin UI SEO panel
		try {
			const canonicalPrefix = process.env.EMDASH_SITE_URL ? `${process.env.EMDASH_SITE_URL}/posts/` : '/posts/';
			if (dbEngine === "postgres" || dbEngine === "pg") {
				await sql`
					INSERT INTO _emdash_seo (collection, content_id, seo_title, seo_description, seo_canonical, seo_no_index, created_at, updated_at)
					SELECT 'posts', id, title, excerpt, ${canonicalPrefix} || slug, 0,
					to_char(NOW(), 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'), to_char(NOW(), 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
					FROM ec_posts WHERE excerpt IS NOT NULL AND excerpt != ''
					ON CONFLICT (collection, content_id) DO UPDATE SET
					seo_title = EXCLUDED.seo_title,
					seo_description = EXCLUDED.seo_description,
					seo_canonical = EXCLUDED.seo_canonical,
					updated_at = EXCLUDED.updated_at;
				`.execute(db);
			} else {
				await sql`
					INSERT INTO _emdash_seo (collection, content_id, seo_title, seo_description, seo_canonical, seo_no_index, created_at, updated_at)
					SELECT 'posts', id, title, excerpt, ${canonicalPrefix} || slug, 0,
					datetime('now'), datetime('now')
					FROM ec_posts WHERE excerpt IS NOT NULL AND excerpt != ''
					ON CONFLICT (collection, content_id) DO UPDATE SET
					seo_title = EXCLUDED.seo_title,
					seo_description = EXCLUDED.seo_description,
					seo_canonical = EXCLUDED.seo_canonical,
					updated_at = EXCLUDED.updated_at;
				`.execute(db);
			}
			console.log("SEO metadata synchronized to _emdash_seo table");
		} catch (e) {
			console.warn("SEO metadata sync skipped or failed:", e?.message);
		}
	} finally {
		await db.destroy();
	}
}

await main();
