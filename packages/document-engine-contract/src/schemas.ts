import { z } from "zod";

export const DOCUMENT_ENGINE_CONTRACT_VERSION = "0.9.0" as const;

export const documentLaneSchema = z.enum(["digital", "mixed", "scan"]);

export const pdfPointSchema = z.object({
	x: z.number(),
	y: z.number(),
});

export const pdfRectSchema = z.object({
	bottom: z.number(),
	left: z.number(),
	right: z.number(),
	top: z.number(),
});

export const pdfMatrixSchema = z.object({
	a: z.number(),
	b: z.number(),
	c: z.number(),
	d: z.number(),
	e: z.number(),
	f: z.number(),
});

export const pdfColorSchema = z.object({
	alpha: z.number().int().min(0).max(255),
	blue: z.number().int().min(0).max(255),
	green: z.number().int().min(0).max(255),
	red: z.number().int().min(0).max(255),
});

export const documentObjectSchema = z.object({
	bounds: pdfRectSchema,
	confidence: z.number().min(0).max(1).optional(),
	editability: z
		.enum(["direct", "reconstruct", "structural", "unknown"])
		.optional(),
	id: z.string().min(1),
	kind: z.enum(["form", "image", "path", "text", "unknown"]),
	pageIndex: z.number().int().nonnegative(),
	source: z
		.object({
			containerXrefs: z.array(z.number().int().positive()).optional(),
			contentSequence: z.number().int().nonnegative().optional(),
			xref: z.number().int().positive().optional(),
		})
		.optional(),
});

export const editableTextRunSchema = z.object({
	bounds: pdfRectSchema,
	color: pdfColorSchema,
	fontFamily: z.string(),
	fontName: z.string(),
	fontSize: z.number().nonnegative(),
	id: z.string().min(1),
	matrix: pdfMatrixSchema,
	pageIndex: z.number().int().nonnegative(),
	text: z.string(),
});

export const textLineSchema = z.object({
	alignment: z
		.enum(["center", "justify", "left", "right", "unknown"])
		.optional(),
	baseline: pdfPointSchema.optional(),
	bounds: pdfRectSchema,
	confidence: z.number().min(0).max(1).optional(),
	direction: z.enum(["ltr", "rtl", "ttb", "unknown"]).optional(),
	id: z.string().min(1),
	pageIndex: z.number().int().nonnegative(),
	runIds: z.array(z.string().min(1)),
	text: z.string(),
	writingMode: z.enum(["horizontal", "rotated", "vertical"]).optional(),
});

export const textParagraphSchema = z.object({
	alignment: z.enum(["center", "justify", "left", "right", "unknown"]),
	bounds: pdfRectSchema,
	confidence: z.number().min(0).max(1).optional(),
	direction: z.enum(["ltr", "rtl", "ttb", "unknown"]),
	id: z.string().min(1),
	kind: z.enum(["body", "heading", "label", "list-item", "unknown"]).optional(),
	lineIds: z.array(z.string().min(1)),
	pageIndex: z.number().int().nonnegative(),
	regionId: z.string().min(1).optional(),
	text: z.string(),
});

export const documentRegionSchema = z.object({
	alignment: z
		.enum(["center", "justify", "left", "right", "unknown"])
		.optional(),
	bounds: pdfRectSchema,
	confidence: z.number().min(0).max(1).optional(),
	id: z.string().min(1),
	kind: z.enum([
		"body",
		"column",
		"figure",
		"footer",
		"form",
		"header",
		"table",
		"unknown",
	]),
	objectIds: z.array(z.string().min(1)),
	pageIndex: z.number().int().nonnegative(),
	parentId: z.string().min(1).optional(),
});

export const pageClassificationEvidenceSchema = z.object({
	fullPageImageCount: z.number().int().nonnegative(),
	hiddenTextCharacterCount: z.number().int().nonnegative(),
	hiddenTextObjectCount: z.number().int().nonnegative(),
	imageCoverage: z.number().min(0).max(1),
	imageObjectCount: z.number().int().nonnegative(),
	visibleTextCharacterCount: z.number().int().nonnegative(),
	visibleTextObjectCount: z.number().int().nonnegative(),
});

export const pageClassificationSchema = z.object({
	confidence: z.number().min(0).max(1),
	evidence: pageClassificationEvidenceSchema,
	reasons: z.array(z.string().min(1)),
});

export const pdfPageInfoSchema = z.object({
	classification: pageClassificationSchema,
	height: z.number().positive(),
	imageCoverage: z.number().min(0).max(1),
	imageObjectCount: z.number().int().nonnegative(),
	index: z.number().int().nonnegative(),
	lane: documentLaneSchema,
	rotation: z.number().int().multipleOf(90),
	textCharacterCount: z.number().int().nonnegative(),
	textObjectCount: z.number().int().nonnegative(),
	width: z.number().positive(),
});

export const loadedPdfDocumentSchema = z.object({
	currentSha256: z
		.string()
		.regex(/^[a-f0-9]{64}$/u)
		.optional(),
	id: z.string().min(1).optional(),
	lane: documentLaneSchema,
	name: z.string().min(1),
	pageCount: z.number().int().positive(),
	pages: z.array(pdfPageInfoSchema),
	revision: z.number().int().nonnegative().optional(),
	sizeBytes: z.number().int().nonnegative().optional(),
	sourceSha256: z
		.string()
		.regex(/^[a-f0-9]{64}$/u)
		.optional(),
});

export const structuredWarningSchema = z.object({
	code: z.string().min(1),
	details: z.record(z.string(), z.unknown()).optional(),
	message: z.string().min(1),
	objectId: z.string().min(1).optional(),
	pageIndex: z.number().int().nonnegative().optional(),
	severity: z.enum(["error", "info", "warning"]),
});

export const standardValidationReportSchema = z.object({
	compliant: z.boolean(),
	durationMs: z.number().nonnegative(),
	failedChecks: z.number().int().nonnegative(),
	failedRules: z.number().int().nonnegative(),
	failures: z.array(
		z.object({
			clause: z.string(),
			description: z.string(),
			examples: z.array(
				z.object({
					context: z.string(),
					message: z.string(),
				}),
			),
			failedChecks: z.number().int().nonnegative(),
			specification: z.string(),
			testNumber: z.number().int().nonnegative(),
		}),
	),
	passedChecks: z.number().int().nonnegative(),
	passedRules: z.number().int().nonnegative(),
	profile: z.enum([
		"pdfa-1b",
		"pdfa-2b",
		"pdfa-2u",
		"pdfa-3b",
		"pdfa-3u",
		"pdfa-4",
		"pdfua-1",
		"pdfua-2",
	]),
	profileName: z.string().min(1),
	sourceSha256: z.string().regex(/^[a-f0-9]{64}$/u),
	statement: z.string().min(1),
	validator: z.object({
		name: z.literal("veraPDF"),
		version: z.string().min(1),
	}),
});

export const documentInspectionSchema = z.object({
	accessibility: z.object({
		displayDocumentTitle: z.boolean(),
		language: z.string(),
		markInfoMarked: z.boolean(),
		markInfoSuspects: z.boolean(),
		metadataTitle: z.string(),
		readingOrder: z.array(
			z.object({
				childXrefs: z.array(z.number().int().positive()),
				editable: z.boolean(),
				parentRole: z.string().min(1),
				parentXref: z.number().int().positive(),
				unparsedKidCount: z.number().int().nonnegative(),
			}),
		),
		rootXref: z.number().int().positive().nullable(),
		structureElements: z.array(
			z.object({
				actualText: z.string(),
				alternateText: z.string(),
				childXrefs: z.array(z.number().int().positive()),
				language: z.string(),
				pageIndex: z.number().int().nonnegative().nullable(),
				parentXref: z.number().int().positive().nullable(),
				role: z.string().min(1),
				title: z.string(),
				xref: z.number().int().positive(),
			}),
		),
		tagged: z.boolean(),
	}),
	annotations: z.array(
		z.object({
			content: z.string().optional(),
			flags: z.number().int(),
			id: z.string(),
			opacity: z.number().min(0).max(1).optional(),
			pageIndex: z.number().int().nonnegative(),
			rect: pdfRectSchema,
			subject: z.string().optional(),
			title: z.string().optional(),
			type: z.string(),
			typeCode: z.number().int().nonnegative(),
			xref: z.number().int().positive(),
		}),
	),
	bookmarks: z.array(
		z.object({
			destination: z
				.object({
					collapse: z.boolean().optional(),
					kind: z.number().int().optional(),
					page: z.number().int().optional(),
					point: pdfPointSchema.optional(),
					xref: z.number().int().optional(),
					zoom: z.number().optional(),
				})
				.optional(),
			level: z.number().int().positive(),
			pageNumber: z.number().int(),
			title: z.string(),
		}),
	),
	catalog: z.record(
		z.string(),
		z.object({
			kind: z.string(),
			present: z.boolean(),
			value: z.unknown(),
		}),
	),
	depth: z.enum(["basic", "deep"]),
	document: z.object({
		authentication: z.enum(["none", "owner", "user"]),
		encrypted: z.boolean(),
		fastWebAccess: z.boolean(),
		formFieldCount: z.number().int().nonnegative(),
		format: z.string(),
		metadata: z.record(z.string(), z.string()),
		needsPassword: z.boolean(),
		pageCount: z.number().int().positive(),
		permissions: z.number().int(),
		producer: z.string(),
		signatureCount: z.number().int().nonnegative(),
		signatureFieldCount: z.number().int().nonnegative(),
		signatureFlags: z.number().int(),
		tagged: z.boolean(),
		versionCount: z.number().int().nonnegative(),
		xfa: z.boolean(),
	}),
	fonts: z.array(
		z.object({
			baseFont: z.string(),
			embedded: z.boolean(),
			encoding: z.string(),
			extension: z.string(),
			name: z.string(),
			pageIndexes: z.array(z.number().int().nonnegative()),
			subset: z.boolean(),
			type: z.string(),
			xref: z.number().int().nonnegative(),
		}),
	),
	forms: z.array(
		z.object({
			buttonStates: z.array(z.string()),
			checked: z.boolean(),
			choiceValues: z.array(z.string()),
			cryptographicStatus: z.enum(["not-signed", "not-verified"]),
			editable: z.boolean(),
			fieldFlags: z.number().int(),
			fieldLabel: z.string(),
			fieldName: z.string(),
			fieldType: z.string(),
			fieldTypeCode: z.number().int(),
			hasJavaScript: z.boolean(),
			isSignature: z.boolean(),
			maxLength: z.number().int().nonnegative(),
			multiline: z.boolean(),
			noExport: z.boolean(),
			onState: z.string().nullable(),
			pageIndex: z.number().int().nonnegative(),
			password: z.boolean(),
			readOnly: z.boolean(),
			rect: pdfRectSchema,
			required: z.boolean(),
			signed: z.boolean(),
			value: z.string(),
			valuePresent: z.boolean(),
			xref: z.number().int().positive(),
		}),
	),
	images: z.array(
		z.object({
			bitsPerComponent: z.number().int().nonnegative(),
			colorSpace: z.string(),
			editable: z.boolean(),
			filter: z.string(),
			height: z.number().int().positive(),
			name: z.string(),
			occurrences: z.array(
				z.object({
					pageIndex: z.number().int().nonnegative(),
					rect: pdfRectSchema,
				}),
			),
			pageIndexes: z.array(z.number().int().nonnegative()),
			softMaskXref: z.number().int().nonnegative(),
			width: z.number().int().positive(),
			xref: z.number().int().positive(),
		}),
	),
	links: z.array(
		z.object({
			kind: z.number().int(),
			pageIndex: z.number().int().nonnegative(),
			rect: pdfRectSchema,
			targetPageIndex: z.number().int().nonnegative().optional(),
			uri: z.string().optional(),
			xref: z.number().int().nonnegative(),
		}),
	),
	pages: z.array(
		z.object({
			annotationCount: z.number().int().nonnegative(),
			boxes: z.object({
				art: pdfRectSchema,
				bleed: pdfRectSchema,
				crop: pdfRectSchema,
				media: pdfRectSchema,
				trim: pdfRectSchema,
			}),
			drawingCount: z.number().int().nonnegative(),
			fontCount: z.number().int().nonnegative(),
			imageCount: z.number().int().nonnegative(),
			index: z.number().int().nonnegative(),
			linkCount: z.number().int().nonnegative(),
			rotation: z.number().int().multipleOf(90),
			widgetCount: z.number().int().nonnegative(),
			xref: z.number().int().nonnegative(),
		}),
	),
	signatures: z.array(z.record(z.string(), z.unknown())),
	warnings: z.array(structuredWarningSchema),
});

const comparedDocumentSchema = z.object({
	pageCount: z.number().int().nonnegative(),
	sha256: z.string().regex(/^[a-f0-9]{64}$/u),
});

export const documentComparisonSchema = z.object({
	pages: z.array(
		z.object({
			changedPixelBounds: pdfRectSchema.nullable(),
			changedPixelCount: z.number().int().nonnegative(),
			changedPixelRatio: z.number().min(0).max(1),
			dimensionsMatch: z.boolean(),
			pageIndex: z.number().int().nonnegative(),
			textSimilarity: z.number().min(0).max(1),
		}),
	),
	source: comparedDocumentSchema,
	summary: z.object({
		changedPages: z.number().int().nonnegative(),
		meanTextSimilarity: z.number().min(0).max(1),
		pageCountDelta: z.number().int(),
	}),
	target: comparedDocumentSchema,
});

export const redactionResultSchema = z.object({
	expectedText: z.string().optional(),
	pageIndex: z.number().int().nonnegative(),
	rectCount: z.number().int().positive(),
	verification: z.object({
		contentStreamsClear: z.boolean(),
		extractedTextClear: z.boolean(),
		rawBytesClear: z.boolean(),
	}),
});

export const documentModelSchema = z.object({
	contractVersion: z.literal(DOCUMENT_ENGINE_CONTRACT_VERSION),
	document: loadedPdfDocumentSchema,
	lines: z.array(textLineSchema),
	objects: z.array(documentObjectSchema),
	paragraphs: z.array(textParagraphSchema),
	regions: z.array(documentRegionSchema),
	textRuns: z.array(editableTextRunSchema),
	warnings: z.array(structuredWarningSchema).default([]),
});

export const ocrRasterRectSchema = z.object({
	bottom: z.number().nonnegative(),
	left: z.number().nonnegative(),
	right: z.number().nonnegative(),
	top: z.number().nonnegative(),
});

export const ocrCoordinateSpaceSchema = z.object({
	origin: z.literal("top-left"),
	unit: z.literal("pixel"),
	x_direction: z.literal("right"),
	y_direction: z.literal("down"),
});

export const ocrModelRecordSchema = z.object({
	name: z.string().min(1),
	role: z.enum(["text-detection", "text-recognition"]),
	sha256: z.string().regex(/^[a-f0-9]{64}$/u),
	version: z.string().min(1),
});

export const ocrEngineRecordSchema = z.object({
	models: z.array(ocrModelRecordSchema),
	name: z.string().min(1),
	runtime: z.string().min(1),
	runtime_version: z.string().min(1),
	version: z.string().min(1),
});

export const ocrTimingRecordSchema = z.object({
	detection_ms: z.number().nonnegative(),
	load_and_mapping_ms: z.number().nonnegative(),
	recognition_ms: z.number().nonnegative(),
	total_ms: z.number().nonnegative(),
});

export const ocrOrientationRecordSchema = z.object({
	applied_degrees: z.union([
		z.literal(0),
		z.literal(90),
		z.literal(180),
		z.literal(270),
	]),
	confidence: z.number().min(0).max(1),
	detected_degrees: z.union([
		z.literal(0),
		z.literal(90),
		z.literal(180),
		z.literal(270),
	]),
});

export const ocrWarningSchema = z.object({
	code: z.string().min(1),
	message: z.string().min(1),
});

export const ocrWordRecordSchema = z.object({
	bbox: ocrRasterRectSchema,
	confidence: z.number().min(0).max(1).nullable().optional(),
	corrected_text: z.string().nullable().optional(),
	id: z.string().min(1),
	text: z.string(),
});

export const ocrLineRecordSchema = z.object({
	bbox: ocrRasterRectSchema.optional(),
	confidence: z.number().min(0).max(1).nullable().optional(),
	id: z.string().min(1),
	text: z.string(),
	words: z.array(ocrWordRecordSchema),
});

export const ocrPageRecordSchema = z.object({
	artifact_version: z.literal("1.0.0").optional(),
	coordinate_space: ocrCoordinateSpaceSchema.optional(),
	dpi: z.number().positive(),
	engine: ocrEngineRecordSchema.optional(),
	height: z.number().positive(),
	lines: z.array(ocrLineRecordSchema),
	page_number: z.number().int().positive(),
	plain_text: z.string(),
	source_image: z.string(),
	source_sha256: z
		.string()
		.regex(/^[a-f0-9]{64}$/u)
		.nullable()
		.optional(),
	timing: ocrTimingRecordSchema.optional(),
	orientation: ocrOrientationRecordSchema.optional(),
	warnings: z.array(ocrWarningSchema).optional(),
	width: z.number().positive(),
});

export const ENGINE_CAPABILITY_NAMES = [
	"accessibility.metadata.update",
	"accessibility.reading-order.set",
	"annotation.add",
	"annotation.delete",
	"document.compare",
	"document.export",
	"document.inspect",
	"document.load",
	"document.merge",
	"document.split",
	"document.unlock",
	"document.verify",
	"form.create",
	"form.fill",
	"form.flatten",
	"image.delete",
	"image.insert",
	"image.replace",
	"image.transform",
	"link.add",
	"link.delete",
	"metadata.update",
	"ocr.searchable-layer.add",
	"ocr.searchable-pdf.create",
	"outline.set",
	"page.boxes.normalize",
	"page.crop",
	"page.delete",
	"page.duplicate",
	"page.extract",
	"page.insert",
	"page.margins.add",
	"page.move",
	"page.header-footer.add",
	"page.number.add",
	"page.render",
	"page.reorder",
	"page.resize",
	"page.rotate",
	"page.watermark.add",
	"redaction.apply",
	"scan.patch",
	"standard.validate",
	"text.extract",
	"text.layout.analyze",
	"text.replace",
	"text.reflow",
	"text.runs.list",
] as const;

export const engineCapabilitySchema = z.enum(ENGINE_CAPABILITY_NAMES);

export type EngineCapability = z.infer<typeof engineCapabilitySchema>;

export const CAPABILITY_GROUPS = {
	accessibility: [
		"accessibility.metadata.update",
		"accessibility.reading-order.set",
	],
	annotation: ["annotation.add", "annotation.delete"],
	document: [
		"document.compare",
		"document.export",
		"document.inspect",
		"document.load",
		"document.merge",
		"document.split",
		"document.unlock",
		"document.verify",
	],
	form: ["form.create", "form.fill", "form.flatten"],
	image: ["image.delete", "image.insert", "image.replace", "image.transform"],
	link: ["link.add", "link.delete"],
	metadata: ["metadata.update"],
	ocr: ["ocr.searchable-layer.add", "ocr.searchable-pdf.create"],
	outline: ["outline.set"],
	page: [
		"page.boxes.normalize",
		"page.crop",
		"page.delete",
		"page.duplicate",
		"page.extract",
		"page.insert",
		"page.margins.add",
		"page.move",
		"page.header-footer.add",
		"page.number.add",
		"page.render",
		"page.reorder",
		"page.resize",
		"page.rotate",
		"page.watermark.add",
	],
	redaction: ["redaction.apply"],
	scan: ["scan.patch"],
	standard: ["standard.validate"],
	text: [
		"text.extract",
		"text.layout.analyze",
		"text.replace",
		"text.reflow",
		"text.runs.list",
	],
} as const satisfies Record<string, readonly EngineCapability[]>;

export const engineCapabilitiesSchema = z.object({
	acceleration: z.array(
		z.object({
			available: z.boolean(),
			device: z.string().optional(),
			kind: z.enum(["cpu", "cuda", "openvino", "tensorrt", "wasm", "webgpu"]),
			version: z.string().optional(),
		}),
	),
	cache: z
		.object({
			artifacts: z.array(
				z.object({
					name: z.string().min(1),
					role: z.enum(["engine", "model"]),
					sha256: z.string().regex(/^[a-f0-9]{64}$/u),
					sizeBytes: z.number().int().nonnegative(),
					version: z.string().optional(),
				}),
			),
			manifestSha256: z.string().regex(/^[a-f0-9]{64}$/u),
		})
		.optional(),
	capabilities: z.array(engineCapabilitySchema),
	contractVersion: z.literal(DOCUMENT_ENGINE_CONTRACT_VERSION),
	engine: z.object({
		execution: z.enum(["browser", "hosted-service", "local-service"]),
		id: z.string().min(1),
		libraries: z.array(
			z.object({
				licenseSpdx: z.string().optional(),
				name: z.string().min(1),
				source: z.string().optional(),
				version: z.string().min(1),
			}),
		),
		licenses: z.array(
			z.object({
				name: z.string().min(1),
				scope: z.string().min(1),
				spdx: z.string().optional(),
			}),
		),
		name: z.string().min(1),
		version: z.string().min(1),
	}),
	limits: z.object({
		maxConcurrentJobs: z.number().int().positive().optional(),
		maxDocumentBytes: z.number().int().positive().optional(),
		maxOcrPageWorkers: z.number().int().positive().optional(),
		maxPages: z.number().int().positive().optional(),
		supportsCancellation: z.boolean(),
		supportsStreamingProgress: z.boolean(),
	}),
	models: z.array(
		z.object({
			name: z.string().min(1),
			role: z.string().min(1),
			runtime: z.string().min(1),
			sha256: z
				.string()
				.regex(/^[a-f0-9]{64}$/u)
				.optional(),
			version: z.string().min(1),
		}),
	),
});

export const artifactSchema = z.object({
	createdAt: z.string().min(1),
	id: z.string().min(1),
	kind: z.enum([
		"document",
		"ocr-words",
		"page-render",
		"report",
		"text",
		"thumbnail",
	]),
	mediaType: z.string().min(1),
	metadata: z.record(z.string(), z.unknown()).optional(),
	name: z.string().min(1),
	role: z.enum(["evidence", "intermediate", "output", "source"]),
	sha256: z
		.string()
		.regex(/^[a-f0-9]{64}$/u)
		.optional(),
	sizeBytes: z.number().int().nonnegative(),
	uri: z.string().optional(),
});

const operationEnvelopeFields = {
	contractVersion: z.literal(DOCUMENT_ENGINE_CONTRACT_VERSION),
	documentId: z.string().min(1),
	expectedArtifacts: z.array(artifactSchema.shape.kind).default([]),
	idempotencyKey: z.string().min(1).optional(),
	quality: z.enum(["balanced", "fast", "reference"]).default("balanced"),
	requestId: z.string().min(1),
	signaturePolicy: z
		.enum(["invalidate", "preserve", "reject"])
		.default("reject"),
	sourceSha256: z
		.string()
		.regex(/^[a-f0-9]{64}$/u)
		.optional(),
};

const pageIndexesSchema = z.array(z.number().int().nonnegative()).min(1);

const splitInputSchema = z.discriminatedUnion("strategy", [
	z.object({
		keepBlankPages: z.boolean().default(false),
		maxInkFraction: z.number().min(0).max(1).default(0.002),
		strategy: z.literal("blank-pages"),
		whiteLevel: z.number().int().min(0).max(255).default(245),
	}),
	z.object({
		level: z.number().int().positive().default(1),
		strategy: z.literal("bookmarks"),
	}),
	z.object({
		maxBytes: z.number().int().min(1024),
		strategy: z.literal("file-size"),
	}),
	z.object({
		ranges: z
			.array(
				z.object({
					endPageIndex: z.number().int().nonnegative(),
					name: z.string().min(1).optional(),
					startPageIndex: z.number().int().nonnegative(),
				}),
			)
			.min(1),
		strategy: z.literal("ranges"),
	}),
	z.object({
		groups: z
			.array(
				z.object({
					name: z.string().min(1).optional(),
					pageIndexes: pageIndexesSchema,
				}),
			)
			.min(1),
		strategy: z.literal("selected-pages"),
	}),
]);

const annotationCommonFields = {
	content: z.string().optional(),
	opacity: z.number().min(0).max(1).default(1),
	subject: z.string().optional(),
	title: z.string().optional(),
};

const annotationAddInputSchema = z.discriminatedUnion("kind", [
	z.object({
		...annotationCommonFields,
		color: pdfColorSchema.optional(),
		kind: z.enum(["highlight", "strikeout", "underline"]),
		rects: z.array(pdfRectSchema).min(1),
	}),
	z.object({
		...annotationCommonFields,
		align: z.enum(["center", "left", "right"]).default("left"),
		borderColor: pdfColorSchema.optional(),
		borderWidth: z.number().nonnegative().default(0),
		fillColor: pdfColorSchema.optional(),
		fontSize: z.number().positive().default(11),
		kind: z.literal("free-text"),
		rect: pdfRectSchema,
		rotate: z
			.union([z.literal(0), z.literal(90), z.literal(180), z.literal(270)])
			.default(0),
		text: z.string().min(1),
		textColor: pdfColorSchema.optional(),
	}),
	z.object({
		...annotationCommonFields,
		fillColor: pdfColorSchema.optional(),
		kind: z.literal("shape"),
		rect: pdfRectSchema,
		shape: z.enum(["ellipse", "line", "rectangle"]),
		strokeColor: pdfColorSchema.optional(),
		width: z.number().positive().default(1),
	}),
	z.object({
		...annotationCommonFields,
		kind: z.literal("stamp"),
		rect: pdfRectSchema,
		stamp: z.enum([
			"Approved",
			"AsIs",
			"Confidential",
			"Departmental",
			"Draft",
			"Experimental",
			"Expired",
			"Final",
			"ForComment",
			"ForPublicRelease",
			"NotApproved",
			"NotForPublicRelease",
			"Sold",
			"TopSecret",
		]),
	}),
	z.object({
		...annotationCommonFields,
		icon: z
			.enum([
				"Comment",
				"Help",
				"Insert",
				"Key",
				"NewParagraph",
				"Note",
				"Paragraph",
			])
			.default("Note"),
		kind: z.literal("comment"),
		point: pdfPointSchema,
		text: z.string().min(1),
	}),
	z.object({
		...annotationCommonFields,
		assetId: z.string().min(1),
		description: z.string().optional(),
		fileName: z.string().min(1),
		icon: z.enum(["Graph", "Paperclip", "PushPin", "Tag"]).default("PushPin"),
		kind: z.literal("attachment"),
		point: pdfPointSchema,
	}),
]);

const linkAddInputSchema = z.discriminatedUnion("kind", [
	z.object({
		kind: z.literal("uri"),
		pageIndex: z.number().int().nonnegative(),
		rect: pdfRectSchema,
		uri: z.string().url(),
	}),
	z.object({
		kind: z.literal("page"),
		pageIndex: z.number().int().nonnegative(),
		point: pdfPointSchema.optional(),
		rect: pdfRectSchema,
		targetPageIndex: z.number().int().nonnegative(),
	}),
]);

const metadataFieldsSchema = z.object({
	author: z.string().nullable().optional(),
	creationDate: z.string().nullable().optional(),
	creator: z.string().nullable().optional(),
	keywords: z.string().nullable().optional(),
	modDate: z.string().nullable().optional(),
	producer: z.string().nullable().optional(),
	subject: z.string().nullable().optional(),
	title: z.string().nullable().optional(),
	trapped: z.string().nullable().optional(),
});

const repeatedTextFields = {
	align: z.enum(["center", "left", "right"]).default("center"),
	color: pdfColorSchema.optional(),
	fontSize: z.number().positive().default(10),
	margin: z.number().nonnegative().default(24),
	pageIndexes: pageIndexesSchema,
};

const formFieldInputSchema = z.object({
	choices: z.array(z.string().min(1)).min(2).optional(),
	editableChoice: z.boolean().default(false),
	fontSize: z.number().nonnegative().default(0),
	kind: z.enum(["checkbox", "combobox", "listbox", "text"]),
	label: z.string().min(1).optional(),
	maxLength: z.number().int().nonnegative().default(0),
	multiline: z.boolean().default(false),
	name: z.string().min(1),
	noExport: z.boolean().default(false),
	password: z.boolean().default(false),
	readOnly: z.boolean().default(false),
	rect: pdfRectSchema,
	required: z.boolean().default(false),
	value: z.union([z.boolean(), z.string()]).optional(),
});

const accessibilityMetadataFieldsSchema = z
	.object({
		displayDocumentTitle: z.boolean().optional(),
		language: z
			.string()
			.regex(/^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*$/u)
			.optional(),
		title: z.string().trim().min(1).optional(),
	})
	.refine((fields) => Object.keys(fields).length > 0, {
		message: "At least one accessibility metadata field is required",
	});

export const operationRequestSchema = z.discriminatedUnion("capability", [
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("accessibility.metadata.update"),
		input: z.object({ fields: accessibilityMetadataFieldsSchema }),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("accessibility.reading-order.set"),
		input: z.object({
			childXrefs: z.array(z.number().int().positive()).min(1),
			parentXref: z.number().int().positive(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("annotation.add"),
		input: z.object({
			annotation: annotationAddInputSchema,
			pageIndex: z.number().int().nonnegative(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("annotation.delete"),
		input: z.object({
			pageIndex: z.number().int().nonnegative(),
			xref: z.number().int().nonnegative(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("document.compare"),
		input: z.object({
			compareDocumentId: z.string().min(1),
			renderScale: z.number().positive().default(1),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("document.export"),
		input: z.object({
			format: z.literal("pdf"),
			optimize: z.boolean().optional(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("document.inspect"),
		input: z.object({
			pageIndexes: z.array(z.number().int().nonnegative()).optional(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("document.verify"),
		input: z.object({
			pageIndexes: z.array(z.number().int().nonnegative()).optional(),
			renderScale: z.number().positive().optional(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("document.load"),
		input: z.object({ sourceArtifactId: z.string().min(1) }),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("document.merge"),
		input: z.object({
			outputName: z.string().min(1).optional(),
			sources: z
				.array(
					z.object({
						documentId: z.string().min(1),
						pageIndexes: pageIndexesSchema.optional(),
					}),
				)
				.min(1),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("document.split"),
		input: splitInputSchema,
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("document.unlock"),
		input: z.object({}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("form.create"),
		input: z.object({
			field: formFieldInputSchema,
			pageIndex: z.number().int().nonnegative(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("form.fill"),
		input: z.object({
			pageIndex: z.number().int().nonnegative(),
			value: z.union([z.boolean(), z.string()]),
			xref: z.number().int().positive(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("form.flatten"),
		input: z.object({}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("image.delete"),
		input: z.object({
			pageIndex: z.number().int().nonnegative(),
			xref: z.number().int().positive(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("image.insert"),
		input: z.object({
			assetId: z.string().min(1),
			keepProportion: z.boolean().default(true),
			pageIndex: z.number().int().nonnegative(),
			rect: pdfRectSchema,
			rotate: z
				.union([z.literal(0), z.literal(90), z.literal(180), z.literal(270)])
				.default(0),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("image.replace"),
		input: z.object({
			assetId: z.string().min(1),
			pageIndex: z.number().int().nonnegative(),
			xref: z.number().int().positive(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("image.transform"),
		input: z.object({
			keepProportion: z.boolean().default(true),
			pageIndex: z.number().int().nonnegative(),
			rect: pdfRectSchema,
			rotate: z
				.union([z.literal(0), z.literal(90), z.literal(180), z.literal(270)])
				.default(0),
			xref: z.number().int().positive(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("link.add"),
		input: linkAddInputSchema,
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("link.delete"),
		input: z.object({
			pageIndex: z.number().int().nonnegative(),
			xref: z.number().int().nonnegative(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("metadata.update"),
		input: z.object({ fields: metadataFieldsSchema }),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("ocr.searchable-layer.add"),
		input: z.object({
			includePagesWithText: z.boolean().optional(),
			wordsArtifactId: z.string().min(1),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("outline.set"),
		input: z.object({
			items: z.array(
				z.object({
					level: z.number().int().positive(),
					pageIndex: z.number().int().nonnegative(),
					point: pdfPointSchema.optional(),
					title: z.string().min(1),
				}),
			),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("ocr.searchable-pdf.create"),
		input: z.object({
			deskew: z.boolean().default(false),
			languages: z
				.array(z.enum(["eng", "fas"]))
				.length(1)
				.default(["eng"]),
			pageIndexes: z.array(z.number().int().nonnegative()).optional(),
			rotatePages: z.boolean().default(false),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("page.boxes.normalize"),
		input: z.object({
			pageIndexes: pageIndexesSchema,
			reference: z.enum(["crop", "media"]).default("media"),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("page.crop"),
		input: z.object({ pageIndexes: pageIndexesSchema, rect: pdfRectSchema }),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("page.delete"),
		input: z.object({ pageIndex: z.number().int().nonnegative() }),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("page.duplicate"),
		input: z.object({
			destinationIndex: z.number().int().nonnegative().optional(),
			pageIndex: z.number().int().nonnegative(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("page.extract"),
		input: z.object({ pageIndexes: pageIndexesSchema }),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("page.insert"),
		input: z.object({
			destinationIndex: z.number().int().nonnegative(),
			sourceDocumentId: z.string().min(1),
			sourcePageIndexes: pageIndexesSchema.optional(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("page.header-footer.add"),
		input: z.object({
			...repeatedTextFields,
			position: z.enum(["footer", "header"]),
			text: z.string().min(1),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("page.margins.add"),
		input: z.object({
			bottom: z.number().nonnegative().default(0),
			left: z.number().nonnegative().default(0),
			pageIndexes: pageIndexesSchema,
			right: z.number().nonnegative().default(0),
			top: z.number().nonnegative().default(0),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("page.number.add"),
		input: z.object({
			...repeatedTextFields,
			format: z.string().min(1).default("{page}"),
			position: z.enum([
				"bottom-center",
				"bottom-left",
				"bottom-right",
				"top-center",
				"top-left",
				"top-right",
			]),
			startAt: z.number().int().default(1),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("page.move"),
		input: z.object({
			destinationIndex: z.number().int().nonnegative(),
			pageIndex: z.number().int().nonnegative(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("page.render"),
		input: z.object({
			format: z.enum(["png", "rgba"]).default("rgba"),
			pageIndex: z.number().int().nonnegative(),
			scale: z.number().positive().optional(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("page.reorder"),
		input: z.object({ pageIndexes: pageIndexesSchema }),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("page.resize"),
		input: z.object({
			height: z.number().positive(),
			mode: z.enum(["fit", "stretch"]).default("fit"),
			pageIndexes: pageIndexesSchema,
			width: z.number().positive(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("page.rotate"),
		input: z.object({
			pageIndex: z.number().int().nonnegative(),
			quarterTurns: z.number().int(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("page.watermark.add"),
		input: z.object({
			color: pdfColorSchema.optional(),
			fontSize: z.number().positive().default(48),
			opacity: z.number().min(0).max(1).default(0.2),
			pageIndexes: pageIndexesSchema,
			rotation: z.number().min(-180).max(180).default(45),
			text: z.string().min(1),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("redaction.apply"),
		input: z.object({
			expectedText: z.string().min(1).optional(),
			fillColor: pdfColorSchema.optional(),
			pageIndex: z.number().int().nonnegative(),
			rects: z.array(pdfRectSchema).min(1),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("scan.patch"),
		input: z.object({
			background: pdfColorSchema.optional(),
			baselineOffset: z.number().optional(),
			fontFamily: z
				.enum(["Liberation Mono", "Liberation Sans", "Liberation Serif"])
				.optional(),
			fontSize: z.number().positive().optional(),
			fontSlant: z.enum(["italic", "upright"]).optional(),
			fontWeight: z.enum(["bold", "regular"]).optional(),
			letterSpacing: z.number().optional(),
			pageIndex: z.number().int().nonnegative(),
			rect: pdfRectSchema,
			sourceText: z.string().optional(),
			text: z.string().min(1),
			textColor: pdfColorSchema.optional(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("standard.validate"),
		input: z.object({
			profile: z.enum([
				"pdfa-1b",
				"pdfa-2b",
				"pdfa-2u",
				"pdfa-3b",
				"pdfa-3u",
				"pdfa-4",
				"pdfua-1",
				"pdfua-2",
			]),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("text.extract"),
		input: z.object({ pageIndex: z.number().int().nonnegative().optional() }),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("text.layout.analyze"),
		input: z.object({
			pageIndexes: z.array(z.number().int().nonnegative()).optional(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("text.replace"),
		input: z.object({ runId: z.string().min(1), text: z.string() }),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("text.reflow"),
		input: z.object({
			fallbackPolicy: z
				.enum(["compatible", "exact-only", "reject"])
				.default("compatible"),
			fitPolicy: z.enum([
				"adjust-tracking",
				"allow-overflow",
				"expand-frame",
				"preserve-size",
				"reduce-size",
				"wrap-frame",
			]),
			frame: pdfRectSchema.optional(),
			maxTrackingReduction: z.number().nonnegative().optional(),
			minFontSize: z.number().positive().optional(),
			runId: z.string().min(1),
			text: z.string(),
		}),
	}),
	z.object({
		...operationEnvelopeFields,
		capability: z.literal("text.runs.list"),
		input: z.object({ pageIndex: z.number().int().nonnegative() }),
	}),
]);

export const operationMetricsSchema = z.object({
	durationMs: z.number().nonnegative().optional(),
	peakMemoryBytes: z.number().int().nonnegative().optional(),
	values: z.record(z.string(), z.number()).optional(),
});

export const operationErrorSchema = z.object({
	code: z.string().min(1),
	details: z.record(z.string(), z.unknown()).optional(),
	message: z.string().min(1),
	retryable: z.boolean(),
});

export const operationResultSchema = z.object({
	artifacts: z.array(artifactSchema),
	contractVersion: z.literal(DOCUMENT_ENGINE_CONTRACT_VERSION),
	data: z.record(z.string(), z.unknown()).optional(),
	document: loadedPdfDocumentSchema.optional(),
	error: operationErrorSchema.optional(),
	metrics: operationMetricsSchema.optional(),
	requestId: z.string().min(1),
	status: z.enum(["failed", "succeeded"]),
	warnings: z.array(structuredWarningSchema),
});

export const jobProgressSchema = z.object({
	completed: z.number().nonnegative(),
	message: z.string().optional(),
	phase: z.enum([
		"analysis",
		"export",
		"queued",
		"recognition",
		"reconciliation",
		"rendering",
		"upload",
		"verification",
	]),
	total: z.number().positive(),
	unit: z.enum(["bytes", "objects", "pages", "percent", "steps"]),
});

export const jobSchema = z.object({
	artifacts: z.array(artifactSchema),
	createdAt: z.string().min(1),
	error: operationErrorSchema.optional(),
	id: z.string().min(1),
	progress: jobProgressSchema,
	request: operationRequestSchema,
	result: operationResultSchema.optional(),
	status: z.enum(["canceled", "failed", "queued", "running", "succeeded"]),
	updatedAt: z.string().min(1),
	warnings: z.array(structuredWarningSchema),
});

export const progressEventSchema = z.object({
	artifact: artifactSchema.optional(),
	at: z.string().min(1),
	error: operationErrorSchema.optional(),
	jobId: z.string().min(1),
	message: z.string().optional(),
	progress: jobProgressSchema.optional(),
	sequence: z.number().int().nonnegative(),
	type: z.enum([
		"artifact.created",
		"job.canceled",
		"job.completed",
		"job.failed",
		"job.progress",
		"job.queued",
		"job.started",
	]),
	warning: structuredWarningSchema.optional(),
});

export const artifactManifestSchema = z.object({
	contractVersion: z.literal(DOCUMENT_ENGINE_CONTRACT_VERSION),
	engine: engineCapabilitiesSchema,
	evidence: z.array(artifactSchema),
	intermediates: z.array(artifactSchema),
	manifestId: z.string().min(1),
	metrics: operationMetricsSchema.optional(),
	operationRequestId: z.string().min(1),
	outputs: z.array(artifactSchema),
	source: artifactSchema,
	warnings: z.array(structuredWarningSchema),
});

export type Artifact = z.infer<typeof artifactSchema>;
export type ArtifactManifest = z.infer<typeof artifactManifestSchema>;
export type DocumentLane = z.infer<typeof documentLaneSchema>;
export type DocumentComparison = z.infer<typeof documentComparisonSchema>;
export type DocumentInspection = z.infer<typeof documentInspectionSchema>;
export type DocumentModel = z.infer<typeof documentModelSchema>;
export type DocumentObject = z.infer<typeof documentObjectSchema>;
export type DocumentRegion = z.infer<typeof documentRegionSchema>;
export type EditableTextRun = z.infer<typeof editableTextRunSchema>;
export type EngineCapabilities = z.infer<typeof engineCapabilitiesSchema>;
export type EngineJob = z.infer<typeof jobSchema>;
export type EngineProgressEvent = z.infer<typeof progressEventSchema>;
export type LoadedPdfDocument = z.infer<typeof loadedPdfDocumentSchema>;
export type OcrLineRecord = z.infer<typeof ocrLineRecordSchema>;
export type OcrEngineRecord = z.infer<typeof ocrEngineRecordSchema>;
export type OcrModelRecord = z.infer<typeof ocrModelRecordSchema>;
export type OcrPageRecord = z.infer<typeof ocrPageRecordSchema>;
export type OcrTimingRecord = z.infer<typeof ocrTimingRecordSchema>;
export type OcrWordRecord = z.infer<typeof ocrWordRecordSchema>;
export type OperationRequest = z.infer<typeof operationRequestSchema>;
export type OperationResult = z.infer<typeof operationResultSchema>;
export type PdfColor = z.infer<typeof pdfColorSchema>;
export type PdfMatrix = z.infer<typeof pdfMatrixSchema>;
export type PageClassification = z.infer<typeof pageClassificationSchema>;
export type PdfPageInfo = z.infer<typeof pdfPageInfoSchema>;
export type PdfPoint = z.infer<typeof pdfPointSchema>;
export type PdfRect = z.infer<typeof pdfRectSchema>;
export type RedactionResult = z.infer<typeof redactionResultSchema>;
export type StandardValidationReport = z.infer<
	typeof standardValidationReportSchema
>;
export type StructuredWarning = z.infer<typeof structuredWarningSchema>;
export type TextLine = z.infer<typeof textLineSchema>;
export type TextParagraph = z.infer<typeof textParagraphSchema>;

export const CONTRACT_SCHEMA_CATALOG = {
	artifact: artifactSchema,
	"artifact-manifest": artifactManifestSchema,
	"document-model": documentModelSchema,
	"document-inspection": documentInspectionSchema,
	"document-operation": operationRequestSchema,
	"document-operation-result": operationResultSchema,
	"engine-capabilities": engineCapabilitiesSchema,
	job: jobSchema,
	"loaded-document": loadedPdfDocumentSchema,
	"progress-event": progressEventSchema,
	"standard-validation-report": standardValidationReportSchema,
} as const;
