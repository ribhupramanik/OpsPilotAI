type PageHeadingProps = {
  title: string;
  description: string;
};

export default function PageHeading({ title, description }: PageHeadingProps) {
  return (
    <div className="mb-8">
      <h1 className="text-2xl font-semibold tracking-tight lg:text-3xl">
        {title}
      </h1>

      <p className="mt-2 text-sm leading-relaxed text-muted">{description}</p>
    </div>
  );
}
