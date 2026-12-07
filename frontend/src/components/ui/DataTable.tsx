import type { ReactNode } from 'react';

export interface Column<T> {
  key: string;
  header: string;
  render: (row: T) => ReactNode;
  align?: 'start' | 'end' | 'center';
  hideOnMobileCard?: boolean;
}

interface DataTableProps<T> {
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string | number;
  selectedKey?: string | number | null;
  onRowClick?: (row: T) => void;
  renderMobileCard?: (row: T, selected: boolean) => ReactNode;
  empty?: ReactNode;
  caption?: string;
}

/** Responsive data grid: full table on desktop (>=768px), zero-overflow stacked cards on mobile. */
export function DataTable<T>({
  columns,
  rows,
  rowKey,
  selectedKey,
  onRowClick,
  renderMobileCard,
  empty,
  caption,
}: DataTableProps<T>) {
  if (rows.length === 0 && empty) return <>{empty}</>;

  return (
    <>
      <div className="ps-table-wrap">
        <table className="ps-table">
          {caption ? <caption className="visually-hidden">{caption}</caption> : null}
          <thead>
            <tr>
              {columns.map((c) => (
                <th key={c.key} style={c.align ? { textAlign: c.align } : undefined}>
                  {c.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const key = rowKey(row);
              const selected = selectedKey !== undefined && selectedKey === key;
              return (
                <tr
                  key={key}
                  className={[
                    onRowClick ? 'ps-table__row--click' : '',
                    selected ? 'ps-table__row--selected' : '',
                  ]
                    .filter(Boolean)
                    .join(' ')}
                  onClick={onRowClick ? () => onRowClick(row) : undefined}
                >
                  {columns.map((c) => (
                    <td key={c.key} style={c.align ? { textAlign: c.align } : undefined}>
                      {c.render(row)}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="ps-table-cards">
        {rows.map((row) => {
          const key = rowKey(row);
          const selected = selectedKey !== undefined && selectedKey === key;
          if (renderMobileCard) {
            return (
              <div key={key} onClick={onRowClick ? () => onRowClick(row) : undefined}>
                {renderMobileCard(row, selected)}
              </div>
            );
          }
          return (
            <div
              key={key}
              className={['ps-table-card', selected ? 'ps-table-card--selected' : ''].filter(Boolean).join(' ')}
              onClick={onRowClick ? () => onRowClick(row) : undefined}
            >
              {columns
                .filter((c) => !c.hideOnMobileCard)
                .map((c) => (
                  <div key={c.key} className="ps-table-card__kv">
                    <span className="ps-table-card__k">{c.header}</span>
                    <span className="ps-table-card__v">{c.render(row)}</span>
                  </div>
                ))}
            </div>
          );
        })}
      </div>
    </>
  );
}
