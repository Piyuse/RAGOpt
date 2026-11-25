import { useState, type FormEvent } from "react";

export type UploadedDocument = {
  id: string;
  filename: string;
};

type DocumentUploadProps = {
  onUploaded: (document: UploadedDocument) => void;
};

async function uploadDocument(file: File): Promise<UploadedDocument> {
  const body = new FormData();
  body.append("file", file);

  const response = await fetch("/api/documents", {
    method: "POST",
    body,
  });

  if (!response.ok) {
    const error: { detail?: unknown } = await response.json().catch(() => ({}));
    throw new Error(
      typeof error.detail === "string"
        ? error.detail
        : `Upload failed with HTTP ${response.status}.`,
    );
  }

  return response.json();
}

export default function DocumentUpload({ onUploaded }: DocumentUploadProps) {
  const [message, setMessage] = useState("");
  const [uploading, setUploading] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const file = new FormData(event.currentTarget).get("file");

    if (!(file instanceof File)) {
      setMessage("Choose a TXT, PDF, or Markdown file.");
      return;
    }

    setUploading(true);
    setMessage("Uploading…");

    try {
      const document = await uploadDocument(file);
      onUploaded(document); // same as SetActiveDocument(document) in App.tsx
      setMessage(`Uploaded ${document.filename}. Document ID: ${document.id}`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Upload failed.");
    } finally {
      setUploading(false);
    }
  }

  return (
    <form onSubmit={handleSubmit}>
      <label htmlFor="document-file">TXT, PDF, or Markdown document</label>
      <input
        id="document-file"
        name="file"
        type="file"
        accept=".txt,.pdf,.md,.markdown"
        required
      />
      <button type="submit" disabled={uploading}>
        Upload
      </button>
      <p role="status">{message}</p>
    </form>
  );
}
