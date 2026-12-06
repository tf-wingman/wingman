import { ErrorNotice } from "@wingman/ui";
import { words } from "./models";
import {
  useChoices,
  type Collection,
  type Draft,
  type Harness,
  type Template,
  type BaseGroup,
} from "./catalog-model";

export function CatalogFields({
  collection,
  draft,
  setDraft,
  disabled,
}: {
  collection: Collection;
  draft: Draft;
  setDraft: (value: Draft) => void;
  disabled: boolean;
}) {
  const templates = useChoices<Template>("templates");
  const harnesses = useChoices<Harness>("harnesses");
  const supported = harnesses.items
    .filter((item) => item.connector === draft.connector)
    .flatMap((item) => item.supported_settings);
  const models = [...new Set(supported.map((item) => item.model))];
  const efforts = [
    ...new Set(
      supported
        .filter((item) => item.model === draft.default_model)
        .flatMap((item) => item.efforts),
    ),
  ];
  const update = (key: keyof Draft, value: string | string[]) =>
    setDraft({ ...draft, [key]: value });
  return (
    <fieldset className="membership-fields" disabled={disabled}>
      <label>
        Name
        <input
          required
          maxLength={200}
          value={draft.name}
          onChange={(event) => update("name", event.target.value)}
        />
      </label>
      <label>
        Description
        <textarea
          value={draft.description}
          onChange={(event) => update("description", event.target.value)}
        />
      </label>
      {collection === "groups" ? (
        <>
          <label>
            Base responsibility
            <select
              value={draft.base_group}
              onChange={(event) =>
                update("base_group", event.target.value as BaseGroup)
              }
            >
              {["wingman", "coordinator", "project_manager", "drone"].map(
                (value) => (
                  <option key={value} value={value}>
                    {words(value)}
                  </option>
                ),
              )}
            </select>
          </label>
          <p className="muted">
            The group inherits this responsibility's cardinality and Task-role
            eligibility. Creating a definition does not create an agent.
          </p>
        </>
      ) : (
        <>
          <label>
            Coding tool connector
            <input
              required
              list="catalog-connectors"
              value={draft.connector}
              onChange={(event) => update("connector", event.target.value)}
            />
          </label>
          <datalist id="catalog-connectors">
            {[
              ...new Set(
                harnesses.items
                  .filter((item) => item.supported_settings.length)
                  .map((item) => item.connector),
              ),
            ].map((value) => (
              <option key={value} value={value} />
            ))}
          </datalist>
          <label>
            Instructions
            <textarea
              value={draft.instructions}
              onChange={(event) => update("instructions", event.target.value)}
            />
          </label>
          <label>
            Default model
            <input
              required
              list="catalog-models"
              value={draft.default_model}
              onChange={(event) => update("default_model", event.target.value)}
            />
          </label>
          <datalist id="catalog-models">
            {models.map((value) => (
              <option key={value} value={value} />
            ))}
          </datalist>
          <label>
            Reasoning effort
            <input
              required
              list="catalog-efforts"
              value={draft.default_effort}
              onChange={(event) => update("default_effort", event.target.value)}
            />
          </label>
          <datalist id="catalog-efforts">
            {efforts.map((value) => (
              <option key={value} value={value} />
            ))}
          </datalist>
          <p className="muted">
            Suggestions come from observed connector capabilities. Hangar
            validates the chosen model and effort.
          </p>
          <ErrorNotice
            error={harnesses.error}
            retry={() => harnesses.refetch()}
          />
          {harnesses.hasNextPage && (
            <button
              type="button"
              disabled={harnesses.isFetchingNextPage}
              onClick={() => harnesses.fetchNextPage()}
            >
              More connector suggestions
            </button>
          )}
        </>
      )}
      <fieldset className="template-options">
        <legend>Compatible templates</legend>
        <ErrorNotice
          error={templates.error}
          retry={() => templates.refetch()}
        />
        {templates.items.map((template) => (
          <label key={template.id}>
            <input
              type="checkbox"
              checked={draft.compatible_template_ids.includes(template.id)}
              onChange={(event) =>
                update(
                  "compatible_template_ids",
                  event.target.checked
                    ? [...draft.compatible_template_ids, template.id]
                    : draft.compatible_template_ids.filter(
                        (id) => id !== template.id,
                      ),
                )
              }
            />
            {template.name}
          </label>
        ))}
        {templates.isLoading && <p>Loading templates…</p>}
        {templates.hasNextPage && (
          <button
            type="button"
            disabled={templates.isFetchingNextPage}
            onClick={() => templates.fetchNextPage()}
          >
            More templates
          </button>
        )}
      </fieldset>
    </fieldset>
  );
}
