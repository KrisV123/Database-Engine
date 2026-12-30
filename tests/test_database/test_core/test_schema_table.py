import pytest
import struct
import json
import re
from pathlib import Path
from collections.abc import Generator
from textwrap import dedent
from typing import Any

from tests.test_database.test_model.test import Test
from database.core.table_schema import (
    get_byte_model_tuple, get_attr_offset_dict, get_attr_struct_dict,
    get_endianness_symbol,
    TableSchemaError, TableSchema
)

class Test_get_byte_model_list:
    
    @pytest.mark.parametrize(
        "model_str, model_list",
        [
            ('I 20s 20s B', ('I', '20s', '20s', 'B')),
            ('x20s20sB', ('x', '20s', '20s', 'B')),
            ('I20s   20sB', ('I', '20s', '20s', 'B')),
            ('', ())
        ],
        ids=[
            'default',
            'without space',
            'extra_space',
            'empty'
        ]
    )
    def test_get_byte_model_list(self,
                                 model_str: str,
                                 model_list: tuple[str, ...]):
        assert get_byte_model_tuple(model_str) == model_list

    @pytest.mark.parametrize(
        "model_str, error, error_msg",
        [
            ('I 20s s20 B', AttributeError, 'invalid byte model'),
            ('I 20s p B', AttributeError, 'invalid byte model'),
            ('I20ssB', AttributeError, 'invalid byte model')
        ]
    )
    def test_get_byte_model_list_errors(self,
                                        model_str: str,
                                        error: type[Exception],
                                        error_msg: str):
        with pytest.raises(error, match=error_msg):
            get_byte_model_tuple(model_str)


class Test_get_attr_offset_dict:

    @pytest.mark.parametrize(
        "byte_model_list, attributes, expect_dict",
        [
            (
                ('I', '20s', '20s', 'B'), ('id', 'name', 'surname', 'is_responsible'),
                {
                    'id': 0,
                    'name': struct.calcsize('I'),
                    'surname': struct.calcsize('I 20s'),
                    'is_responsible': struct.calcsize('I 20s 20s')
                }
            ),
            (
                ('i', '13s', 'f', 'b'), ('a', 'b', 'c', 'd'),
                {
                    'a': 0,
                    'b': struct.calcsize('< i'),
                    'c': struct.calcsize('< i 13s'),
                    'd': struct.calcsize('< i 13s f')
                }
            )
        ]
    )
    def test_get_attr_offset_dict_sanity(self,
                                         byte_model_list: tuple[str, ...],
                                         attributes: tuple[str, ...],
                                         expect_dict: dict[str, int]):
        assert expect_dict == get_attr_offset_dict(byte_model_list, attributes)

    def test_get_attr_offset_dict_wrong_alligment(self):
        byte_model_list = ('i', '13s', 'f', 'b')
        attributes = ('a', 'b', 'c', 'd')
        expect_dict = {
            'a': 0,
            'b': struct.calcsize('i'),
            'c': struct.calcsize('i 13s'),
            'd': struct.calcsize('i 13s f')
        }
        assert expect_dict != get_attr_offset_dict(byte_model_list, attributes)

    def test_get_attr_offset_dict_different_size(self):
        byte_model_list = ('i', '13s')
        attributes = ('id',)
        error_msg = (
            'byte model have different ammount of unpack characters thant attributes in table\n'
            'byte_model_list size: 2\n'
            'attributes size: 1'
        )
        with pytest.raises(TableSchemaError, match=error_msg):
            get_attr_offset_dict(byte_model_list, attributes)


@pytest.mark.parametrize(
    "endianness_symbol, attr_ctype_dict, expect_dict",
    [
        (
            '<',
            {
                'id': 'I',
                'name': '20s',
                'surname': '20s',
                'is_responsible': 'B'
            },
            {
                'id': struct.Struct('<I'),
                'name': struct.Struct('<20s'),
                'surname': struct.Struct('<20s'),
                'is_responsible': struct.Struct('<B')
            }
        ),
        (
            '@',
            {
                'id': 'L',
                'nickname': '10s',
                'email': '34s',
            },
            {
                'id': struct.Struct('@L'),
                'nickname': struct.Struct('@10s'),
                'email': struct.Struct('@34s')
            }
        ),
        (
            '',
            {
                'num': 'd',
                'height': 'f',
                'pascal_string': '20p',
                'None': 'x'
            },
            {
                'num': struct.Struct('d'),
                'height': struct.Struct('f'),
                'pascal_string': struct.Struct('20p'),
                'None': struct.Struct('x')
            }
        )
    ]
)
def test_get_attr_struct_dict(endianness_symbol: str,
                              attr_ctype_dict: dict[str, str],
                              expect_dict: dict[str, struct.Struct]):
    new_dict = get_attr_struct_dict(endianness_symbol, attr_ctype_dict)
    assert new_dict.keys() == expect_dict.keys()
    for old_struct, new_struct in zip(expect_dict, new_dict):
        assert old_struct.format == new_struct.format


@pytest.mark.parametrize(
    "byte_model, expect_symbol",
    [
        ('< I b f', '<'),
        ('> f 20s', '>'),
        ('@ 7s 30p', '@'),
        ('! ! !', '!'),
        ('20s', ''),
        ('f d', ''),
        ('', ''),
    ]
)
def test_get_endianness_symbol(byte_model: str, expect_symbol: str):
    assert expect_symbol == get_endianness_symbol(byte_model)


class Test_TableSchema:

    @pytest.fixture
    def init_clean_meta(self) -> Generator[None]:
        test_init_path = Path('tests/test_database/test_model/data/meta.json')
        test_init_path.unlink(missing_ok=True)
        yield
        test_init_path.unlink(missing_ok=True)

    class Test_init_meta:

        def test_init_meta_no_error(self, init_clean_meta: Generator[None]):
            table_schema = TableSchema.init_meta(Test)
            assert table_schema.model_name == 'Test'
            assert table_schema.attributes == ('id', 'name', 'surname', 'birth_date', 'email', 'phone_num')
            assert table_schema.primary_key == ('id',)
            assert table_schema.byte_model == Test.byte_model # type: ignore
            assert table_schema.durability == True
            assert table_schema.integrity == True

        def test_init_meta_on_disk_data(self, init_clean_meta: Generator[None]):
            TableSchema.init_meta(Test)

            with open(Test.path / 'data/meta.json', 'r') as f:
                meta_dict = json.load(f)

            assert meta_dict['model_name'] == 'Test'
            assert meta_dict['attributes'] == ['id', 'name', 'surname', 'birth_date', 'email', 'phone_num']
            assert meta_dict['primary_key'] == ['id']
            assert meta_dict['byte_model'] == Test.byte_model # type: ignore
            assert meta_dict['durability'] == True
            assert meta_dict['integrity'] == True


    def test_create_schema_from_file(self, init_clean_meta: Generator[None]):
        meta_dict = {
            'model_name': 'Test',
            'attributes': ['id', 'name', 'surname', 'birth_date', 'email', 'phone_num'],
            'primary_key': ['id'],
            'byte_model': Test.byte_model, # type: ignore
            'durability': True,
            'integrity': True
        }
        with open(Test.path / 'data/meta.json', 'w') as f:
            json.dump(meta_dict, f)

        table_schema = TableSchema.create_table_schema_from_file(Test.path)

        assert table_schema.model_name == 'Test'
        assert table_schema.attributes == ('id', 'name', 'surname', 'birth_date', 'email', 'phone_num')
        assert table_schema.primary_key == ('id',)
        assert table_schema.byte_model == Test.byte_model # type: ignore
        assert table_schema.durability == True
        assert table_schema.integrity == True

    class Test_check_table_schema_obj:

        def test_check_table_schema_obj_ok(self):
            meta_dict = {
                'model_name': 'Test',
                'attributes': ('id', 'name', 'surname', 'birth_date', 'email', 'phone_num'),
                'primary_key': ('id',),
                'byte_model': Test.byte_model, # type: ignore
                'durability': True,
                'integrity': True
            }
            TableSchema(Test.path, **meta_dict).check_table_schema_obj(Test)

        @pytest.mark.parametrize(
            "meta_dict, expect_error_msg",
            [
                (
                    {
                        'model_name': 'wasd',
                        'attributes': ('id', 'name', 'surname', 'birth_date', 'email', 'phone_num'),
                        'primary_key': ('id',),
                        'byte_model': Test.byte_model, # type: ignore
                        'durability': True,
                        'integrity': True
                    },
                    dedent("""
                        "model_name" in meta.json and TableSchema does not match
                        class model_name:       'Test'
                        TableSchema model_name: 'wasd'
                        """
                    )
                ),
                (
                    {
                        'model_name': 'Test',
                        'attributes': ('ajdi', 'name', 'surname', 'birth_date', 'email', 'phone_num'),
                        'primary_key': ('id',),
                        'byte_model': Test.byte_model, # type: ignore
                        'durability': True,
                        'integrity': True
                    },
                    dedent("""
                        "attributes" in meta.json and TableSchema does not match
                        class attributes:       ('id', 'name', 'surname', 'birth_date', 'email', 'phone_num')
                        TableSchema attributes: ('ajdi', 'name', 'surname', 'birth_date', 'email', 'phone_num')
                        """
                    )
                ),
                (
                    {
                        'model_name': 'Test',
                        'attributes': ('id', 'name', 'surname', 'birth_date', 'email', 'phone_num'),
                        'primary_key': ('zle_id',),
                        'byte_model': Test.byte_model, # type: ignore
                        'durability': True,
                        'integrity': True
                    },
                    dedent("""
                        "primary_key" in meta.json and TableSchema does not match
                        class primary_key:       ('id',)
                        TableSchema primary_key: ('zle_id',)
                        """
                    )
                ),
                (
                    {
                        'model_name': 'Test',
                        'attributes': ('id', 'name', 'surname', 'birth_date', 'email', 'phone_num'),
                        'primary_key': ('id',),
                        'byte_model': '< d 20s 20s 10s 40s 13s',
                        'durability': True,
                        'integrity': True
                    },
                    dedent("""
                        "byte_model" in meta.json and TableSchema does not match
                        class byte_model:       '< l 20s 20s 10s 40s 13s'
                        TableSchema byte_model: '< d 20s 20s 10s 40s 13s'
                        """
                    )
                ),
                (
                    {
                        'model_name': 'Test',
                        'attributes': ('id', 'name', 'surname', 'birth_date', 'email', 'phone_num'),
                        'primary_key': ('id',),
                        'byte_model': Test.byte_model, # type: ignore
                        'durability': False,
                        'integrity': False
                    },
                    dedent("""
                        "durability" in meta.json and TableSchema does not match
                        class durability:       True
                        TableSchema durability: False
                        """
                    )
                ),
                (
                    {
                        'model_name': 'Test',
                        'attributes': ('id', 'name', 'surname', 'birth_date', 'email', 'phone_num'),
                        'primary_key': ('id',),
                        'byte_model': Test.byte_model, # type: ignore
                        'durability': True,
                        'integrity': False
                    },
                    dedent("""
                        "integrity" in meta.json and TableSchema does not match
                        class integrity:       True
                        TableSchema integrity: False
                        """
                    )
                ),
            ]
        )
        def test_table_schema_obj_errors(self,
                                         meta_dict: dict[str, Any],
                                         expect_error_msg: str):
            with pytest.raises(TableSchemaError, match=re.escape(expect_error_msg)):
                TableSchema(Test.path, **meta_dict).check_table_schema_obj(Test)


    def test_to_json(self):
        meta_dict = {
            'model_name': 'Test',
            'attributes': ('id', 'name', 'surname', 'birth_date', 'email', 'phone_num'),
            'primary_key': ('id',),
            'byte_model': Test.byte_model, # type: ignore
            'durability': True,
            'integrity': False
        }
        table_schema = TableSchema(Test.path, **meta_dict)

        assert table_schema.to_json() == json.dumps(meta_dict, indent=4)
