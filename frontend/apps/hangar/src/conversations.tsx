import { RefreshCw } from "lucide-react";
import { Link } from "react-router-dom";
import { ErrorNotice, type Page } from "@wingman/ui";
import { ConversationFilters } from "./conversation-filters";
import { conversationFilters, type Conversation } from "./conversation-model";
import { Observed, useDirectory } from "./directory";
import "./conversation.css";

export function ConversationsPage() {
  const { result, search, setSearch, location, retry, controls } = useDirectory<
    Page<Conversation>
  >("conversations", conversationFilters);
  const filterKey = new URLSearchParams(search);
  for (const key of ["cursor", "entry", "selected"]) filterKey.delete(key);
  function destination(id: string, entry?: number) {
    const query = new URLSearchParams(search);
    query.delete("window");
    query.delete("latest");
    query.set("selected", id);
    if (entry) query.set("entry", String(entry));
    else query.delete("entry");
    return `/conversations/${id}?${query}`;
  }
  return (
    <div className="page">
      <div className="page-heading">
        <h1>Conversations</h1>
        <button disabled={result.isFetching} onClick={() => result.refetch()}>
          <RefreshCw size={15} aria-hidden="true" />
          Refresh
        </button>
      </div>
      <ConversationFilters
        key={filterKey.toString()}
        initial={search}
        apply={(query) => setSearch(query, { state: { previousCursors: [] } })}
      />
      <ErrorNotice
        error={result.error}
        retry={retry}
        observedAt={result.dataUpdatedAt}
      />
      {!result.data ? (
        result.isLoading && (
          <div className="skeleton" aria-label="Loading Conversations" />
        )
      ) : !result.data.items.length ? (
        <div className="empty">No matching Conversations.</div>
      ) : (
        <>
          <div className="table-wrap">
            <table>
              <caption className="sr-only">
                Stored Conversations and matching entries
              </caption>
              <thead>
                <tr>
                  <th>Agent</th>
                  <th>Node</th>
                  <th>Latest entry</th>
                  <th>Matches</th>
                </tr>
              </thead>
              <tbody>
                {result.data.items.map((conversation) => (
                  <tr
                    key={conversation.id}
                    className={
                      search.get("selected") === conversation.id
                        ? "selected"
                        : ""
                    }
                  >
                    <td>
                      <Link
                        to={destination(conversation.id)}
                        state={location.state}
                      >
                        {conversation.agent.label || conversation.agent.id}
                      </Link>
                      <span className="subline mono">
                        {conversation.id.slice(0, 8)}…
                        {conversation.id.slice(-6)}
                      </span>
                    </td>
                    <td>{conversation.node.label || conversation.node.id}</td>
                    <td>
                      <Observed at={conversation.latest_at} />
                    </td>
                    <td>
                      <div className="conversation-hits">
                        {conversation.matching_anchors.map((anchor) => (
                          <Link
                            key={anchor.entry_id}
                            to={destination(conversation.id, anchor.sequence)}
                            state={location.state}
                            aria-current={
                              search.get("selected") === conversation.id &&
                              search.get("entry") === String(anchor.sequence)
                                ? "true"
                                : undefined
                            }
                          >
                            Entry {anchor.sequence}
                          </Link>
                        ))}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {controls}
        </>
      )}
    </div>
  );
}
