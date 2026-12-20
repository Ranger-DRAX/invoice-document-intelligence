import { DocumentReview } from "@/components/DocumentReview";

export default async function DocumentDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <DocumentReview documentId={id} />;
}
