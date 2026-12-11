/** Resolved media reference from getSiteSettings() */
export interface MediaReference {
	mediaId: string;
	alt?: string;
	url?: string;
}

export interface BlogSiteIdentitySettings {
	url?: string;
	title?: string;
	tagline?: string;
	logo?: MediaReference;
	favicon?: MediaReference;
}

const DEFAULT_SITE_TITLE = "LAB laboratory";
const DEFAULT_SITE_TAGLINE = "Exploring by experimenting.";

export function resolveBlogSiteIdentity(settings?: BlogSiteIdentitySettings) {
	return {
		siteTitle: settings?.title ?? DEFAULT_SITE_TITLE,
		siteTagline: settings?.tagline ?? DEFAULT_SITE_TAGLINE,
		siteLogo: settings?.logo?.url ? settings.logo : null,
	};
}

export function resolvePublicSiteUrl(
	settings: { url?: string } | undefined,
	request: Request,
	fallbackUrl: URL,
): string {
	if (settings?.url) {
		try {
			const parsed = new URL(settings.url);
			if (parsed.protocol === "http:" || parsed.protocol === "https:") {
				return parsed.origin;
			}
		} catch {
			// Fall back to forwarded headers or request URL
		}
	}

	const forwardedHost = request.headers.get("x-forwarded-host");
	if (forwardedHost) {
		const host = forwardedHost.split(",")[0]?.trim();
		if (host) {
			const rawProto = (request.headers.get("x-forwarded-proto") || "https")
				.split(",")[0]
				?.trim()
				.toLowerCase();
			const proto = rawProto === "http" || rawProto === "https" ? rawProto : "https";
			return `${proto}://${host}`;
		}
	}

	return fallbackUrl.origin;
}
