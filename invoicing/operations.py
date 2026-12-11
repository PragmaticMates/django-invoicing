"""Migration operations that work on every database Django supports."""
import copy

from django.contrib.postgres.operations import AddIndexConcurrently
from django.db.migrations.operations import AddIndex
from django.db.models.expressions import OrderBy


def _portable(index):
    """The index without NULLS FIRST/LAST, which only PostgreSQL accepts in an index."""
    expressions = []
    for expression in index.expressions:
        if isinstance(expression, OrderBy) and (expression.nulls_first or expression.nulls_last):
            expression = copy.copy(expression)
            expression.nulls_first = expression.nulls_last = None
        expressions.append(expression)
    portable = index.clone()
    portable.expressions = tuple(expressions)
    return portable


class AddIndexConcurrentlyOnPostgres(AddIndexConcurrently):
    """Builds the index concurrently on PostgreSQL (the table stays writable); elsewhere a plain index."""

    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        if schema_editor.connection.vendor == 'postgresql':
            return super().database_forwards(app_label, schema_editor, from_state, to_state)
        model = to_state.apps.get_model(app_label, self.model_name)
        if self.allow_migrate_model(schema_editor.connection.alias, model):
            schema_editor.add_index(model, _portable(self.index))

    def database_backwards(self, app_label, schema_editor, from_state, to_state):
        if schema_editor.connection.vendor == 'postgresql':
            return super().database_backwards(app_label, schema_editor, from_state, to_state)
        return AddIndex.database_backwards(self, app_label, schema_editor, from_state, to_state)
