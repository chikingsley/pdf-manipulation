import type {
	DocumentComparison,
	DocumentInspection,
	DocumentModel,
	EditableTextRun,
	EngineCapabilities,
	LoadedPdfDocument,
	OcrPageRecord,
	PdfColor,
	PdfPoint,
	PdfRect,
	RedactionResult,
	StandardValidationReport,
} from "./schemas";

export interface RenderedPdfPage {
	height: number;
	rgba: Uint8ClampedArray<ArrayBuffer>;
	width: number;
}

export interface PdfInput {
	bytes: Uint8Array;
	name: string;
	pageIndexes?: number[];
}

export interface BinaryInput {
	bytes: Uint8Array;
	mediaType: string;
	name: string;
}

export interface DocumentLoadOptions {
	password?: string;
}

export interface AccessibilityMetadataInput {
	displayDocumentTitle?: boolean;
	language?: string;
	title?: string;
}

export type SignatureMutationPolicy = "invalidate" | "preserve" | "reject";
export type DocumentStandardProfile =
	| "pdfa-1b"
	| "pdfa-2b"
	| "pdfa-2u"
	| "pdfa-3b"
	| "pdfa-3u"
	| "pdfa-4"
	| "pdfua-1"
	| "pdfua-2";

export interface FormFieldInput {
	choices?: string[];
	editableChoice?: boolean;
	fontSize?: number;
	kind: "checkbox" | "combobox" | "listbox" | "text";
	label?: string;
	maxLength?: number;
	multiline?: boolean;
	name: string;
	noExport?: boolean;
	password?: boolean;
	readOnly?: boolean;
	rect: PdfRect;
	required?: boolean;
	value?: boolean | string;
}

interface AnnotationCommon {
	content?: string;
	opacity?: number;
	subject?: string;
	title?: string;
}

export type AnnotationInput =
	| (AnnotationCommon & {
			color?: PdfColor;
			kind: "highlight" | "strikeout" | "underline";
			rects: PdfRect[];
	  })
	| (AnnotationCommon & {
			align?: "center" | "left" | "right";
			borderColor?: PdfColor;
			borderWidth?: number;
			fillColor?: PdfColor;
			fontSize?: number;
			kind: "free-text";
			rect: PdfRect;
			rotate?: 0 | 90 | 180 | 270;
			text: string;
			textColor?: PdfColor;
	  })
	| (AnnotationCommon & {
			fillColor?: PdfColor;
			kind: "shape";
			rect: PdfRect;
			shape: "ellipse" | "line" | "rectangle";
			strokeColor?: PdfColor;
			width?: number;
	  })
	| (AnnotationCommon & {
			kind: "stamp";
			rect: PdfRect;
			stamp:
				| "Approved"
				| "AsIs"
				| "Confidential"
				| "Departmental"
				| "Draft"
				| "Experimental"
				| "Expired"
				| "Final"
				| "ForComment"
				| "ForPublicRelease"
				| "NotApproved"
				| "NotForPublicRelease"
				| "Sold"
				| "TopSecret";
	  })
	| (AnnotationCommon & {
			icon?:
				| "Comment"
				| "Help"
				| "Insert"
				| "Key"
				| "NewParagraph"
				| "Note"
				| "Paragraph";
			kind: "comment";
			point: PdfPoint;
			text: string;
	  })
	| (AnnotationCommon & {
			description?: string;
			file: BinaryInput;
			icon?: "Graph" | "Paperclip" | "PushPin" | "Tag";
			kind: "attachment";
			point: PdfPoint;
	  });

export type LinkInput =
	| { kind: "uri"; rect: PdfRect; uri: string }
	| {
			kind: "page";
			point?: PdfPoint;
			rect: PdfRect;
			targetPageIndex: number;
	  };

export interface OutlineItem {
	level: number;
	pageIndex: number;
	point?: PdfPoint;
	title: string;
}

export interface RepeatedTextOptions {
	align?: "center" | "left" | "right";
	color?: PdfColor;
	fontSize?: number;
	margin?: number;
	pageIndexes: number[];
}

export interface DerivedPdf {
	bytes: Uint8Array<ArrayBuffer>;
	name: string;
	pageCount: number;
	pageIndexes: number[];
	sha256: string;
	sizeBytes: number;
}

export interface PageMargins {
	bottom: number;
	left: number;
	right: number;
	top: number;
}

export type DocumentSplitOptions =
	| {
			keepBlankPages?: boolean;
			maxInkFraction?: number;
			strategy: "blank-pages";
			whiteLevel?: number;
	  }
	| { level?: number; strategy: "bookmarks" }
	| { maxBytes: number; strategy: "file-size" }
	| {
			ranges: Array<{
				endPageIndex: number;
				name?: string;
				startPageIndex: number;
			}>;
			strategy: "ranges";
	  }
	| {
			groups: Array<{ name?: string; pageIndexes: number[] }>;
			strategy: "selected-pages";
	  };

export interface TextReplacementResult {
	after: EditableTextRun;
	before: EditableTextRun;
	objectCountAfter: number;
	objectCountBefore: number;
}

export type TextFitPolicy =
	| "adjust-tracking"
	| "allow-overflow"
	| "expand-frame"
	| "preserve-size"
	| "reduce-size"
	| "wrap-frame";

export interface TextReflowOptions {
	fallbackPolicy?: "compatible" | "exact-only" | "reject";
	fitPolicy: TextFitPolicy;
	frame?: PdfRect;
	maxTrackingReduction?: number;
	minFontSize?: number;
}

export interface TextReflowResult {
	affectedRunIds: string[];
	alignment: "center" | "left" | "right";
	anchors: Array<{
		bounds: PdfRect;
		runId: string;
		text: string;
	}>;
	changeBounds: PdfRect;
	confidence: number;
	dependencyGraph: {
		columnBounds: PdfRect | null;
		columnIndex: number | null;
		confidence: number;
		movedRunIds: string[];
	};
	fallback: {
		family: string;
		licenseSpdx: string | null;
		path: string | null;
		reason: string;
		sha256: string;
		source: "embedded-subset" | "exact-full-font" | "compatible-fallback";
		style: string;
		version: string | null;
	};
	fitPolicy: TextFitPolicy;
	fontSize: number;
	frame: PdfRect;
	lineHeight: number;
	renderedLines: string[];
	shape: {
		clusterCount: number;
		direction: "ltr" | "rtl" | "ttb";
		glyphCount: number;
		requiresComplexRenderer: boolean;
		unsafeBreakClusters: number[];
		width: number;
	};
	shiftedByPoints: number;
	tracking: number;
	warnings: string[];
}

export interface ScanPatchOptions {
	background?: PdfColor;
	baselineOffset?: number;
	fontFamily?: "Liberation Mono" | "Liberation Sans" | "Liberation Serif";
	fontSize?: number;
	fontSlant?: "italic" | "upright";
	fontWeight?: "bold" | "regular";
	letterSpacing?: number;
	rect: PdfRect;
	sourceText?: string;
	text: string;
	textColor?: PdfColor;
}

export interface SearchableLayerOptions {
	glyphlessFontBytes?: Uint8Array;
	includePagesWithText?: boolean;
}

export interface SearchableLayerResult {
	pagesApplied: number;
	pagesSkipped: number;
	wordsInserted: number;
}

export interface SearchablePdfOptions {
	deskew?: boolean;
	languages?: Array<"eng" | "fas">;
	pageIndexes?: number[];
	rotatePages?: boolean;
}

export interface SearchablePdfResult extends SearchableLayerResult {
	records: OcrPageRecord[];
	runtime: string;
}

/**
 * Backend-neutral editor surface used by the UI.
 *
 * Browser, local-service, and hosted-service adapters implement this same
 * interface. Transport details and native PDF object pointers stay private to
 * each adapter; public object identifiers are opaque strings.
 */
export interface DocumentEngine {
	setStructureReadingOrder: (
		parentXref: number,
		childXrefs: number[],
	) => Promise<void>;
	updateAccessibilityMetadata: (
		fields: AccessibilityMetadataInput,
	) => Promise<void>;
	validateStandard: (
		profile: DocumentStandardProfile,
	) => Promise<StandardValidationReport>;
	addAnnotation: (
		pageIndex: number,
		annotation: AnnotationInput,
	) => Promise<number>;
	addPageMargins: (
		pageIndexes: number[],
		margins: PageMargins,
	) => Promise<void>;
	addSearchableTextLayer: (
		records: OcrPageRecord[],
		options?: SearchableLayerOptions,
	) => Promise<SearchableLayerResult>;
	addHeaderFooter: (
		position: "footer" | "header",
		text: string,
		options: RepeatedTextOptions,
	) => Promise<void>;
	addLink: (pageIndex: number, link: LinkInput) => Promise<number>;
	addPageNumbers: (
		format: string,
		position:
			| "bottom-center"
			| "bottom-left"
			| "bottom-right"
			| "top-center"
			| "top-left"
			| "top-right",
		startAt: number,
		options: RepeatedTextOptions,
	) => Promise<void>;
	addWatermark: (
		text: string,
		options: {
			color?: PdfColor;
			fontSize?: number;
			opacity?: number;
			pageIndexes: number[];
			rotation?: number;
		},
	) => Promise<void>;
	close: () => void;
	compareDocument: (
		input: PdfInput,
		renderScale?: number,
	) => Promise<DocumentComparison>;
	createSearchablePdf: (
		options?: SearchablePdfOptions,
	) => Promise<SearchablePdfResult>;
	cropPages: (pageIndexes: number[], rect: PdfRect) => Promise<void>;
	deletePage: (pageIndex: number) => Promise<void>;
	deleteAnnotation: (pageIndex: number, xref: number) => Promise<void>;
	deleteImage: (pageIndex: number, xref: number) => Promise<void>;
	deleteLink: (pageIndex: number, xref: number) => Promise<void>;
	duplicatePage: (
		pageIndex: number,
		destinationIndex?: number,
	) => Promise<void>;
	dispose: () => void;
	extractText: (pageIndex?: number) => Promise<string>;
	extractPages: (pageIndexes: number[]) => Promise<DerivedPdf>;
	createFormField: (
		pageIndex: number,
		field: FormFieldInput,
	) => Promise<number>;
	fillFormField: (
		pageIndex: number,
		xref: number,
		value: boolean | string,
	) => Promise<void>;
	flattenFormFields: () => Promise<void>;
	getCapabilities: () => Promise<EngineCapabilities>;
	getDocument: () => LoadedPdfDocument;
	getInspection: () => Promise<DocumentInspection>;
	getDocumentModel: (pageIndexes?: number[]) => Promise<DocumentModel>;
	getTextRuns: (pageIndex: number) => Promise<EditableTextRun[]>;
	load: (
		bytes: Uint8Array,
		name: string,
		options?: DocumentLoadOptions,
	) => Promise<LoadedPdfDocument>;
	insertPages: (input: PdfInput, destinationIndex: number) => Promise<void>;
	insertImage: (
		pageIndex: number,
		image: BinaryInput,
		rect: PdfRect,
		options?: { keepProportion?: boolean; rotate?: 0 | 90 | 180 | 270 },
	) => Promise<number>;
	mergeDocuments: (inputs: PdfInput[], outputName?: string) => Promise<void>;
	unlockDocument: () => Promise<void>;
	movePage: (pageIndex: number, destinationIndex: number) => Promise<void>;
	normalizePageBoxes: (
		pageIndexes: number[],
		reference?: "crop" | "media",
	) => Promise<void>;
	patchScanRegion: (
		pageIndex: number,
		options: ScanPatchOptions,
	) => Promise<void>;
	renderPage: (pageIndex: number, scale?: number) => Promise<RenderedPdfPage>;
	replaceText: (runId: string, text: string) => Promise<TextReplacementResult>;
	replaceImage: (
		pageIndex: number,
		xref: number,
		image: BinaryInput,
	) => Promise<void>;
	reorderPages: (pageIndexes: number[]) => Promise<void>;
	resizePages: (
		pageIndexes: number[],
		width: number,
		height: number,
		mode?: "fit" | "stretch",
	) => Promise<void>;
	reflowText: (
		runId: string,
		text: string,
		options: TextReflowOptions,
	) => Promise<TextReflowResult>;
	rotatePage: (pageIndex: number, quarterTurns: number) => Promise<void>;
	setOutline: (items: OutlineItem[]) => Promise<void>;
	setSignatureMutationPolicy: (policy: SignatureMutationPolicy) => void;
	save: () => Promise<Uint8Array<ArrayBuffer>>;
	splitDocument: (options: DocumentSplitOptions) => Promise<DerivedPdf[]>;
	transformImage: (
		pageIndex: number,
		xref: number,
		rect: PdfRect,
		options?: { keepProportion?: boolean; rotate?: 0 | 90 | 180 | 270 },
	) => Promise<void>;
	applyRedactions: (
		pageIndex: number,
		rects: PdfRect[],
		options?: { expectedText?: string; fillColor?: PdfColor },
	) => Promise<RedactionResult>;
	updateMetadata: (
		fields: Partial<
			Record<
				| "author"
				| "creationDate"
				| "creator"
				| "keywords"
				| "modDate"
				| "producer"
				| "subject"
				| "title"
				| "trapped",
				string | null
			>
		>,
	) => Promise<void>;
}
