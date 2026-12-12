import DocumentsWorkspaceTabs from "./_components/DocumentsWorkspaceTabs";

export default function DocumentsLayout({ children }: { children: React.ReactNode }) {
  return <>
    <DocumentsWorkspaceTabs />
    {children}
  </>;
}
