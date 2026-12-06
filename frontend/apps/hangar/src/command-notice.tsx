import { ApiError } from "@wingman/ui";

export function CommandNotice({ error }: { error: Error | null }) {
  if (!error) return null;
  return (
    <div className="error-notice" role="alert">
      <div>
        <p>{error.message}</p>
        {error instanceof ApiError && (
          <>
            {!!error.body.fields?.length && (
              <ul>
                {error.body.fields.map((field, index) => (
                  <li key={index}>
                    {field.path}: {field.reason}
                  </li>
                ))}
              </ul>
            )}
            {!!error.body.blockers?.length && (
              <ul>
                {error.body.blockers.map((blocker, index) => (
                  <li key={index}>
                    {blocker.kind}: {blocker.label || blocker.id}
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </div>
    </div>
  );
}
