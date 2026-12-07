import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, RefreshCw } from "lucide-react";
import {
  Link,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import { CopyValue, ErrorNotice, useConnection, type Page } from "@wingman/ui";
import { CatalogEditor, type CatalogAction } from "./catalog-editor";
import {
  useChoices,
  useDefinition,
  type CatalogRecord,
  type Collection,
  type Template,
} from "./catalog-model";
import { Observed, useDirectory } from "./directory";
import { words } from "./models";
import "./catalog.css";

function CatalogInspector({
  collection,
  id,
  act,
}: {
  collection: Collection;
  id: string;
  act: (action: CatalogAction) => void;
}) {
  const [search] = useSearchParams();
  const detail = useDefinition(collection, id);
  const { items: templates } = useChoices<Template>("templates");
  const record = detail.data?.data;
  return (
    <aside className="inspector" aria-label="Definition details">
      <div className="inspector-heading">
        <h2>{record?.name || "Definition"}</h2>
        <Link to={`/${collection}?${search}`} aria-label="Back to definitions">
          <ArrowLeft size={18} />
        </Link>
      </div>
      <ErrorNotice error={detail.error} retry={() => detail.refetch()} />
      {record && (
        <>
          <CopyValue value={record.id} />
          <p>{record.description}</p>
          <dl>
            <div>
              <dt>Origin</dt>
              <dd>{words(record.origin)}</dd>
            </div>
            <div>
              <dt>Revision</dt>
              <dd>{record.revision}</dd>
            </div>
            <div>
              <dt>Live instances</dt>
              <dd>{record.live_usage}</dd>
            </div>
            {record.source_id && (
              <div>
                <dt>Cloned from</dt>
                <dd>
                  <Link to={`/${collection}/${record.source_id}`}>
                    {record.source_id}
                  </Link>{" "}
                  · Revision {record.source_revision}
                </dd>
              </div>
            )}
            {record.retired_at && (
              <div>
                <dt>Retired</dt>
                <dd>
                  <Observed at={record.retired_at} />
                </dd>
              </div>
            )}
            {"base_group" in record ? (
              <>
                <div>
                  <dt>Base responsibility</dt>
                  <dd>{words(record.base_group)}</dd>
                </div>
                <div>
                  <dt>Cardinality</dt>
                  <dd>{words(record.cardinality)}</dd>
                </div>
                <div>
                  <dt>Task worker eligible</dt>
                  <dd>{record.worker_eligible ? "Yes" : "No"}</dd>
                </div>
              </>
            ) : (
              <>
                <div>
                  <dt>Connector</dt>
                  <dd>{record.connector}</dd>
                </div>
                <div>
                  <dt>Default model</dt>
                  <dd className="mono">{record.default_model}</dd>
                </div>
                <div>
                  <dt>Reasoning effort</dt>
                  <dd>{record.default_effort}</dd>
                </div>
                <div>
                  <dt>Instructions</dt>
                  <dd className="stored-text">{record.instructions}</dd>
                </div>
              </>
            )}
            <div>
              <dt>Compatible templates</dt>
              <dd>
                <ul>
                  {record.compatible_template_ids.map((value) => (
                    <li key={value}>
                      {templates.find(({ id }) => id === value)?.name || value}
                    </li>
                  ))}
                </ul>
              </dd>
            </div>
          </dl>
          {!record.retired_at && (
            <div className="catalog-actions">
              <button
                className={record.origin === "built_in" ? "primary" : ""}
                onClick={() => act({ mode: "clone", source: record })}
              >
                Clone
              </button>
              {record.origin === "custom" && (
                <>
                  <button onClick={() => act({ mode: "edit", source: record })}>
                    Edit
                  </button>
                  <button
                    onClick={() => act({ mode: "remove", source: record })}
                  >
                    Remove
                  </button>
                </>
              )}
            </div>
          )}
        </>
      )}
    </aside>
  );
}

export function CatalogPage({ collection }: { collection: Collection }) {
  const { id } = useParams();
  const navigate = useNavigate();
  const { api } = useConnection();
  const cache = useQueryClient();
  const [action, setAction] = useState<CatalogAction | null>(null);
  const directory = useDirectory<Page<CatalogRecord>>(collection);
  const { result, search, location, retry, controls } = directory;
  const label = collection === "groups" ? "Groups" : "Harness profiles";
  return (
    <div className="page">
      <div className="page-heading">
        <h1>{label}</h1>
        <div className="catalog-actions">
          <button
            className="primary"
            onClick={() => setAction({ mode: "add" })}
          >
            Add {collection === "groups" ? "group" : "harness"}
          </button>
          <button disabled={result.isFetching} onClick={() => result.refetch()}>
            <RefreshCw size={15} aria-hidden="true" />
            Refresh
          </button>
        </div>
      </div>
      <div className={`record-workspace ${id ? "has-detail" : ""}`}>
        <section className="catalog-panel" aria-label={label}>
          <ErrorNotice
            error={result.error}
            retry={retry}
            observedAt={result.dataUpdatedAt}
          />
          {!result.data ? (
            result.isLoading && (
              <div className="skeleton" aria-label="Loading definitions" />
            )
          ) : !result.data.items.length ? (
            <div className="empty">No active definitions.</div>
          ) : (
            <>
              <div className="table-wrap">
                <table>
                  <caption className="sr-only">{label}</caption>
                  <thead>
                    <tr>
                      <th>Name</th>
                      <th>Origin</th>
                      <th>
                        {collection === "groups"
                          ? "Responsibility"
                          : "Connector"}
                      </th>
                      <th className="numeric">Revision</th>
                      <th className="numeric">Live instances</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.data.items.map((record) => (
                      <tr
                        key={record.id}
                        className={id === record.id ? "selected" : ""}
                      >
                        <td>
                          <Link
                            to={`/${collection}/${record.id}?${search}`}
                            state={location.state}
                          >
                            {record.name}
                          </Link>
                          <span className="subline">{record.description}</span>
                        </td>
                        <td>{words(record.origin)}</td>
                        <td>
                          {"base_group" in record
                            ? words(record.base_group)
                            : record.connector}
                        </td>
                        <td className="numeric mono">{record.revision}</td>
                        <td className="numeric mono">{record.live_usage}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {controls}
            </>
          )}
        </section>
        {id && (
          <CatalogInspector
            key={`${collection}/${id}`}
            collection={collection}
            id={id}
            act={setAction}
          />
        )}
      </div>
      {action && (
        <CatalogEditor
          collection={collection}
          action={action}
          close={() => setAction(null)}
          changed={(record) => {
            void cache.invalidateQueries({ queryKey: [api.base] });
            navigate(`/${collection}/${record.id}`);
          }}
        />
      )}
    </div>
  );
}
