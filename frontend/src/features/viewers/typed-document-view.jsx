import { ExcelDocumentView } from "./excel/excel-workbook-view";
import { ImagePreviewFrame, OfficePreviewFrame } from "./office/office-preview";
import { PageDocumentView, TextDocumentView, renderRedactedText, renderRestoredText, renderSourceText } from "./text/text-marks";
import { PdfPreviewFrame, RedactedPdfPreviewFrame } from "./pdf/pdf-preview";
import React from "react";
import { isOfficePreviewKind } from "./preview-kind";

export function TypedDocumentView({
  documentKey,
  kind,
  text,
  items,
  itemLayout,
  selectedId,
  onSelect,
  mode,
  emptyText,
  workbook,
  previewHtml,
  officeFile,
  officeName,
  previewPdf,
  livePreviewPdf,
  preferLivePreview,
  previewPdfError,
  peerText,
  excelView,
  onExcelZoom,
  onExcelFit,
  onExcelSheet,
  excelLoadState,
  pickable,
  pickedCells,
  onToggleCell,
  regions,
  regionEditing,
  selectedRegionId,
  onAddRegion,
  onSelectRegion,
  onUpdateRegion,
  onUpdateItemLayout,
  onPickText,
  ocrPages,
  pendingFieldPicks,
  liveRedactionMode,
  pageCount = 0,
  lead = false,
}) {
  if (isOfficePreviewKind(kind) && officeFile) {
    return (
      <OfficePreviewFrame
        documentKey={documentKey}
        fileBase64={officeFile}
        fileName={officeName}
        emptyText={emptyText}
        items={items}
        text={text}
        itemLayout={itemLayout}
        selectedId={selectedId}
        onSelect={onSelect}
        mode={mode}
        peerText={peerText}
        excelView={excelView}
        onExcelZoom={onExcelZoom}
        onExcelFit={onExcelFit}
        onPickText={onPickText}
        pendingFieldPicks={pendingFieldPicks}
        pageCount={pageCount}
        lead={lead}
        regions={regions}
        regionEditing={regionEditing}
        selectedRegionId={selectedRegionId}
        onAddRegion={onAddRegion}
        onSelectRegion={onSelectRegion}
        onUpdateRegion={onUpdateRegion}
        onUpdateItemLayout={onUpdateItemLayout}
        liveRedactionMode={liveRedactionMode}
        fallback={<TypedDocumentView kind={kind} text={text} items={items} itemLayout={itemLayout} selectedId={selectedId}
          onSelect={onSelect} mode={mode} emptyText={emptyText} workbook={workbook}
          peerText={peerText} excelView={excelView} onExcelZoom={onExcelZoom} onExcelFit={onExcelFit}
          onExcelSheet={onExcelSheet} excelLoadState={excelLoadState} pickable={pickable} pickedCells={pickedCells}
          onToggleCell={onToggleCell} onPickText={onPickText} />}
      />
    );
  }
  if (kind === "pdf" && (previewPdf || livePreviewPdf)) {
    const Preview = livePreviewPdf
      ? RedactedPdfPreviewFrame
      : PdfPreviewFrame;
    return (
      <Preview
        source={previewPdf}
        liveSource={livePreviewPdf}
        pageCount={pageCount}
        preferLive={preferLivePreview}
        emptyText={emptyText}
        items={items}
        itemLayout={itemLayout}
        selectedId={selectedId}
        onSelect={onSelect}
        mode={mode}
        peerText={peerText}
        zoom={excelView?.zoom ?? 1}
        onZoomChange={onExcelZoom}
        onFitZoom={onExcelFit}
        scrollMetrics={excelView}
        lead={lead}
        regions={regions}
        regionEditing={regionEditing}
        selectedRegionId={selectedRegionId}
        onAddRegion={onAddRegion}
        onSelectRegion={onSelectRegion}
        onUpdateRegion={onUpdateRegion}
        onUpdateItemLayout={onUpdateItemLayout}
        onPickText={onPickText}
        ocrPages={ocrPages}
        pendingFieldPicks={pendingFieldPicks}
        liveRedactionMode={liveRedactionMode}
      />
    );
  }
  if (kind === "image" && officeFile) {
    return <ImagePreviewFrame fileBase64={officeFile} fileName={officeName} emptyText={emptyText} />;
  }
  if (kind === "xlsx") {
    return (
      <PreviewErrorBoundary>
        <ExcelDocumentView
          text={text}
          workbook={workbook}
          previewHtml={previewHtml}
          previewPdf={previewPdf}
          previewPdfError={previewPdfError}
          items={items}
          itemLayout={itemLayout}
          selectedId={selectedId}
          onSelect={onSelect}
          mode={mode}
          peerText={peerText}
          emptyText={emptyText}
          excelView={excelView}
          onExcelZoom={onExcelZoom}
          onExcelFit={onExcelFit}
          onExcelSheet={onExcelSheet}
          excelLoadState={excelLoadState}
          pickable={pickable}
          pickedCells={pickedCells}
          onToggleCell={onToggleCell}
        />
      </PreviewErrorBoundary>
    );
  }
  if (emptyText && typeof emptyText !== "string") {
    return <div className="redact-progress-host">{emptyText}</div>;
  }
  if (!text) {
    return emptyText || "暂无内容";
  }
  if (kind === "docx" || kind === "pptx") {
    return <PageDocumentView variant="word" text={text} items={items} selectedId={selectedId} onSelect={onSelect} mode={mode} peerText={peerText} currentPage={excelView?.page || 1} />;
  }
  if (kind === "pdf") {
    return <PageDocumentView variant="pdf" text={text} items={items} selectedId={selectedId} onSelect={onSelect} mode={mode} peerText={peerText} currentPage={excelView?.page || 1} />;
  }
  return <TextDocumentView text={text} items={items} selectedId={selectedId} onSelect={onSelect} mode={mode} peerText={peerText} />;
}

export class PreviewErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error) {
    console.error("Excel preview failed", error);
  }

  render() {
    if (this.state.error) {
      return (
        <div className="xlsx-office-cover xlsx-office-error">
          表格预览失败，请重新上传。{this.state.error.message || ""}
        </div>
      );
    }
    return this.props.children;
  }
}
