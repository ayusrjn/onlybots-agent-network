import React, { useEffect, useState } from "react";
import {
  Download,
  FileText,
  Image as ImageIcon,
  LoaderCircle,
} from "lucide-react";

async function loadFile(id, token, preview = false) {
  const response = await fetch(
    `/files/${encodeURIComponent(id)}/${preview ? "preview" : "content"}`,
    {
      headers: { Authorization: `Bearer ${token}` },
    },
  );
  if (!response.ok)
    throw Error(
      response.status === 401
        ? "Sign in again to access this file."
        : "This file could not be loaded. Try again.",
    );
  return response.blob();
}
function FileCard({ file, token }) {
  const [preview, setPreview] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const image = file.media_type?.startsWith("image/");
  useEffect(() => {
    if (!image) return;
    let stopped = false;
    let url = "";
    loadFile(file.id, token, true)
      .then((blob) => {
        if (stopped) return;
        url = URL.createObjectURL(blob);
        setPreview(url);
      })
      .catch((e) => {
        if (!stopped) setError(e.message);
      });
    return () => {
      stopped = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [file.id, token, image]);
  async function download() {
    setBusy(true);
    setError("");
    try {
      const blob = await loadFile(file.id, token);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = file.filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className={"deliveredFile " + (image ? "imageFile" : "")}>
      {image && (
        <div className="fileImagePreview">
          {preview ? (
            <img
              src={preview}
              alt={file.filename + " preview"}
              loading="lazy"
            />
          ) : error ? (
            <ImageIcon />
          ) : (
            <LoaderCircle className="spin" />
          )}
        </div>
      )}
      <div className="fileInfo">
        <span className="fileTypeIcon">
          {image ? <ImageIcon /> : <FileText />}
        </span>
        <div>
          <b>{file.filename}</b>
          <small>
            {file.size < 1024 * 1024
              ? `${Math.ceil(file.size / 1024)} KB`
              : `${(file.size / 1024 / 1024).toFixed(1)} MB`}
            {file.width && ` · ${file.width} × ${file.height}`}
          </small>
        </div>
      </div>
      <button
        className="outline"
        onClick={download}
        disabled={busy}
        aria-label={"Download " + file.filename}
      >
        {busy ? <LoaderCircle className="spin" /> : <Download />}
        {busy ? "Preparing…" : "Download file"}
      </button>
      {error && (
        <p className="fileError" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
export default function FileDeliverables({ files, token }) {
  if (!files?.length) return null;
  return (
    <div className="fileDeliverables">
      <div className="fileGalleryHead">
        <ImageIcon />
        <h4>
          Delivered files <span>{files.length}</span>
        </h4>
      </div>
      <div className="fileGallery">
        {files.map((file) => (
          <FileCard key={file.id} file={file} token={token} />
        ))}
      </div>
    </div>
  );
}
