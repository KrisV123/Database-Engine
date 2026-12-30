from __future__ import annotations

import struct
from dataclasses import dataclass, field
from json import load, dump, dumps
from pathlib import Path
from math import ceil
from typing import Any
from textwrap import dedent

class TableSchemaError(Exception):
    pass


def get_byte_model_tuple(byte_model: str) -> tuple[str, ...]:
    """
    gets stripped byte_model string and
    return list of every C type from byte_model in list.
    Endianness symbol is removed separated to endianness symbol variable
    """

    if len(byte_model) > 0 and byte_model[0] in ('@', '=', '<', '>', '!'):
        byte_model = byte_model[1:]

    type_list, num_list = [], []
    for char in byte_model:
        if char == ' ':
            continue
        if char.isdigit():
            num_list.append(char)
        elif isinstance(char, str):
            if char in ('s', 'p') and len(num_list) == 0:
                raise AttributeError(
                    'invalid byte model. Types s and p need to have byte ammount'
                )
            typ = ''.join(num_list) + char
            type_list.append(typ)
            num_list = []
    return tuple(type_list)

def get_mask_len(byte_model_list: tuple[str, ...]) -> int:
    "returns mask size in bytes"

    bit_len = len(byte_model_list)
    return ceil(bit_len / 8)

def get_endianness_symbol(byte_model: str) -> str:
    """
    gets stripped byte_model string and
    returns endianness symbol from byte_model string.
    If there isn't any, empty string will be returend
    """

    if len(byte_model) > 0:
        fst_char = byte_model[0]
        return fst_char if fst_char in ('@', '=', '<', '>', '!') else ''
    else:
        return ''

def get_attr_offset_dict(byte_model_list: tuple[str, ...],
                         attributes: tuple[str, ...]) -> dict[str, int]:
    if len(byte_model_list) != len(attributes):
        raise TableSchemaError((
            'byte model have different ammount of unpack characters thant attributes in table\n'
            f'byte_model_list size: {len(byte_model_list)}\n'
            f'attributes size: {len(attributes)}'
        ))
    attr_offset_dict = {}
    offset = 0
    for attr, ctype in zip(attributes, byte_model_list):
        attr_offset_dict[attr] = offset
        offset += struct.calcsize(ctype)
    return attr_offset_dict

def get_attr_struct_dict(endianness_symbol: str, attr_ctype_dict: dict[str, str]) -> dict[str, struct.Struct]:
    return {
        attr: struct.Struct(endianness_symbol + ctype)
        for attr, ctype in attr_ctype_dict.items()
    }


@dataclass(slots=True, frozen=True)
class TableSchema:
    """
    Object, that that holds in-memory data about Model.
    Also cache some derived metadata.
    """

    path: Path # derived data from upper layer of source of truth

    model_name: str
    attributes: tuple[str, ...]
    primary_key: tuple[str, ...]
    byte_model: str

    # logging parameters
    durability: bool
    integrity: bool

    # derived data
    byte_model_tuple: tuple[str, ...] = field(init=False)
    mask_len: int = field(init=False)
    inst_len: int = field(init=False)
    endianness_symbol: str = field(init=False)

    attr_ord_dict: dict[str, int] = field(init=False)
    attr_offset_dict: dict[str, int] = field(init=False)
    attr_ctype_dict: dict[str, str] = field(init=False)
    attr_struct_dict: dict[str, struct.Struct] = field(init=False)

    packer: struct.Struct = field(init=False)

    data_path: Path = field(init=False)
    tomb_path: Path = field(init=False)

    def __post_init__(self):
        if self.durability == False and self.integrity == True:
            raise TableSchemaError('Integrity can not be setted without durability')

        self._set('byte_model', self.byte_model.strip(' '))

        self._set("byte_model_tuple", get_byte_model_tuple(self.byte_model))
        self._set("mask_len", get_mask_len(self.byte_model_tuple))
        self._set("inst_len", self.mask_len + struct.calcsize(self.byte_model))
        self._set("endianness_symbol", get_endianness_symbol(self.byte_model))

        self._set("attr_ord_dict", {attr: ord for ord, attr in enumerate(self.attributes)})
        self._set("attr_offset_dict", get_attr_offset_dict(self.byte_model_tuple, self.attributes))
        self._set("attr_ctype_dict", {attr: ctype for attr, ctype in zip(self.attributes, self.byte_model_tuple)})
        self._set("attr_struct_dict", get_attr_struct_dict(self.endianness_symbol, self.attr_ctype_dict))

        self._set("packer", struct.Struct(self.byte_model))

        self._set("data_path", self.path / "data/data.bin")
        self._set("tomb_path", self.path / "data/tombstone.map")

    def _set(self, attribute: str, val: Any):
        """
        method to attributes of TableSchema to avoid frozen property.
        Not recomended to use, TableSchema should be mutated only internally
        """

        object.__setattr__(self, attribute, val)

    @classmethod
    def init_meta(cls, model: type) -> TableSchema:
        "creates new meta.json in model's data"

        meta = {
            'model_name': model.__name__,
            'attributes': tuple(name for name in model.__slots__),
            'primary_key': model.primary_key,
            'byte_model': model.byte_model,
            'durability': model.durability,
            'integrity': model.integrity
        }
        table_schema = TableSchema(model.path, **meta)

        with open(model.path / 'data/meta.json', 'w') as f:
            dump(meta, f, indent=4)

        return table_schema

    @classmethod
    def create_table_schema_from_file(cls, model_path: Path) -> TableSchema:
        "creates model's TableSchema, witch is memory cache of meta.json"

        with open(model_path / 'data/meta.json', 'r') as f:
            meta: dict = load(f)

        attributes, primary_key = 'attributes', 'primary_key'
        meta[attributes] = tuple(meta[attributes])
        meta[primary_key] = tuple(meta[primary_key])

        return TableSchema(model_path, **meta)

    @classmethod
    def _raise_value_mismatch_error(cls,
                                    attr_name: str,
                                    class_data: Any,
                                    TableSchema_data: Any) -> None:
        raise TableSchemaError(dedent(f"""
            "{attr_name}" in meta.json and TableSchema does not match
            class {attr_name}:       {repr(class_data)}
            TableSchema {attr_name}: {repr(TableSchema_data)}
            """
        ))

    def check_table_schema_obj(self, model: type) -> None:
        "check, if TableSchema object attributes match with model"

        cls_name = model.__name__
        tbl_schema_name = self.model_name
        if cls_name != tbl_schema_name:
            self._raise_value_mismatch_error('model_name', cls_name, tbl_schema_name)

        cls_attributes = tuple(name for name in model.__slots__)
        tbl_schema_attributes = self.attributes
        if cls_attributes != tbl_schema_attributes:
            self._raise_value_mismatch_error('attributes', cls_attributes, tbl_schema_attributes)

        cls_primary_key = model.primary_key
        tbl_schema_primary_key = self.primary_key
        if cls_primary_key != tuple(tbl_schema_primary_key):
            self._raise_value_mismatch_error('primary_key', cls_primary_key, tbl_schema_primary_key)

        cls_byte_model = model.byte_model
        tbl_schema_byte_model = self.byte_model
        if cls_byte_model != tbl_schema_byte_model:
            self._raise_value_mismatch_error('byte_model', cls_byte_model, tbl_schema_byte_model)

        cls_durability = model.durability
        tbl_schema_durability = self.durability
        if cls_durability != tbl_schema_durability:
            self._raise_value_mismatch_error('durability', cls_durability, tbl_schema_durability)

        cls_integrity = model.integrity
        tbl_schema_integrity = self.integrity
        if cls_integrity != tbl_schema_integrity:
            self._raise_value_mismatch_error('integrity', cls_integrity, tbl_schema_integrity)


    @classmethod
    def check_table_schema(cls,
                           model: type,
                           model_path: Path) -> TableSchema:
        """
        Initialize TableSchema from file.
        Check, if model's attributes match with model's meta.json.
        Ater that, returns TableSchema
        """

        table_schema = cls.create_table_schema_from_file(model_path)
        table_schema.check_table_schema_obj(model)
        return table_schema

    def to_json(self) -> str:
        "turns TableSchema object into json string with main data (not derived data)"

        data = {
            'model_name': self.model_name,
            'attributes': self.attributes,
            'primary_key': self.primary_key,
            'byte_model': self.byte_model,
            'durability': self.durability,
            'integrity': self.integrity
        }
        return dumps(data, indent=4)
