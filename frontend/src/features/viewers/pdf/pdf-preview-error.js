export function pdfPreviewFailure(error) {
  const message = String(error?.message || error || "");
  const reloadPage = /fake worker|workerSrc|pdf[.]worker|dynamically imported module|module script.*MIME/i.test(message);
  return reloadPage
    ? { title: "预览组件加载失败", detail: "请刷新页面后重试预览。", reloadPage: true }
    : { title: "预览加载失败", detail: "请重新加载预览，或下载文件查看。", reloadPage: false };
}
