#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
FITS图像检测工具
用于检测天文FITS图像文件的问题
"""

import os
import sys
from pathlib import Path
from typing import List, Dict, Tuple
import argparse
from datetime import datetime
import configparser

try:
    from astropy.io import fits
    import numpy as np
except ImportError:
    print("错误: 需要安装 astropy 库")
    print("请运行: pip install astropy numpy")
    sys.exit(1)


class FITSChecker:
    """FITS文件检查器"""

    def __init__(self, root_dir: str = r"F:\template", config_file: str = None):
        """
        初始化检查器

        Args:
            root_dir: 要检查的根目录，默认为 F:\template
            config_file: 配置文件路径
        """
        self.root_dir = Path(root_dir)
        self.problems = []
        self.config = self._load_config(config_file)

    def _load_config(self, config_file: str = None) -> configparser.ConfigParser:
        """
        加载配置文件

        Args:
            config_file: 配置文件路径

        Returns:
            配置对象
        """
        config = configparser.ConfigParser()

        if config_file and Path(config_file).exists():
            config.read(config_file, encoding='utf-8')
        elif Path('config.ini').exists():
            config.read('config.ini', encoding='utf-8')

        return config
        
    def check_file(self, file_path: Path) -> List[Dict]:
        """
        检查单个FITS文件
        
        Args:
            file_path: FITS文件路径
            
        Returns:
            问题列表，每个问题是一个字典
        """
        issues = []
        
        # 检查1: 文件是否可读取
        try:
            with fits.open(file_path) as hdul:
                # 检查2: 数据是否有非法值
                for i, hdu in enumerate(hdul):
                    if hdu.data is not None:
                        # 检查NaN值
                        if np.isnan(hdu.data).any():
                            issues.append({
                                'file': str(file_path),
                                'type': '数据异常',
                                'detail': f'HDU {i} 包含 NaN 值',
                                'severity': 'warning'
                            })
                        
                        # 检查Inf值
                        if np.isinf(hdu.data).any():
                            issues.append({
                                'file': str(file_path),
                                'type': '数据异常',
                                'detail': f'HDU {i} 包含 Inf 值',
                                'severity': 'warning'
                            })
                
                # 检查3: FOV信息
                primary_header = hdul[0].header
                fov_keywords = ['CDELT1', 'CDELT2', 'CD1_1', 'CD2_2', 'PIXSCALE']
                has_fov_info = any(key in primary_header for key in fov_keywords)
                
                if not has_fov_info:
                    issues.append({
                        'file': str(file_path),
                        'type': 'FOV信息缺失',
                        'detail': f'缺少FOV相关关键字 ({", ".join(fov_keywords)})',
                        'severity': 'warning'
                    })
                else:
                    # 检查FOV值是否合理
                    for key in fov_keywords:
                        if key in primary_header:
                            value = primary_header[key]
                            if isinstance(value, (int, float)):
                                if value == 0 or np.isnan(value) or np.isinf(value):
                                    issues.append({
                                        'file': str(file_path),
                                        'type': 'FOV信息异常',
                                        'detail': f'{key} = {value} (值异常)',
                                        'severity': 'warning'
                                    })
                
        except Exception as e:
            issues.append({
                'file': str(file_path),
                'type': '文件读取失败',
                'detail': str(e),
                'severity': 'error'
            })
        
        return issues
    
    def scan_directory(self) -> List[Dict]:
        """
        扫描目录中的所有FITS文件
        
        Returns:
            所有问题的列表
        """
        if not self.root_dir.exists():
            print(f"错误: 目录不存在: {self.root_dir}")
            return []
        
        print(f"开始扫描目录: {self.root_dir}")
        print("-" * 80)
        
        all_issues = []
        fits_extensions = ['.fits', '.fit', '.fts']
        file_count = 0
        
        # 递归查找所有FITS文件
        for ext in fits_extensions:
            for file_path in self.root_dir.rglob(f'*{ext}'):
                file_count += 1
                print(f"检查文件 [{file_count}]: {file_path.name}")
                issues = self.check_file(file_path)
                all_issues.extend(issues)
        
        print("-" * 80)
        print(f"共检查了 {file_count} 个FITS文件")
        
        return all_issues
    
    def generate_report(self, issues: List[Dict]) -> str:
        """
        生成检查报告
        
        Args:
            issues: 问题列表
            
        Returns:
            报告文本
        """
        report_lines = []
        report_lines.append("=" * 80)
        report_lines.append("FITS文件检查报告")
        report_lines.append(f"检查时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        report_lines.append(f"检查目录: {self.root_dir}")
        report_lines.append("=" * 80)
        report_lines.append("")
        
        if not issues:
            report_lines.append("✓ 未发现问题，所有文件正常！")
        else:
            # 按严重程度分类
            errors = [i for i in issues if i['severity'] == 'error']
            warnings = [i for i in issues if i['severity'] == 'warning']
            
            report_lines.append(f"发现 {len(issues)} 个问题:")
            report_lines.append(f"  - 错误: {len(errors)}")
            report_lines.append(f"  - 警告: {len(warnings)}")
            report_lines.append("")
            
            # 列出错误
            if errors:
                report_lines.append("【错误】")
                report_lines.append("-" * 80)
                for issue in errors:
                    report_lines.append(f"文件: {issue['file']}")
                    report_lines.append(f"类型: {issue['type']}")
                    report_lines.append(f"详情: {issue['detail']}")
                    report_lines.append("")
            
            # 列出警告
            if warnings:
                report_lines.append("【警告】")
                report_lines.append("-" * 80)
                for issue in warnings:
                    report_lines.append(f"文件: {issue['file']}")
                    report_lines.append(f"类型: {issue['type']}")
                    report_lines.append(f"详情: {issue['detail']}")
                    report_lines.append("")
            
            # 列出所有有问题的文件路径
            report_lines.append("【有问题的文件列表】")
            report_lines.append("-" * 80)
            problem_files = sorted(set(issue['file'] for issue in issues))
            for i, file_path in enumerate(problem_files, 1):
                report_lines.append(f"{i}. {file_path}")
        
        report_lines.append("")
        report_lines.append("=" * 80)
        
        return "\n".join(report_lines)
    
    def run(self, save_report: bool = True) -> None:
        """
        运行检查并生成报告

        Args:
            save_report: 是否保存报告到文件
        """
        issues = self.scan_directory()
        report = self.generate_report(issues)

        print("\n" + report)

        if save_report:
            # 从配置文件读取报告文件名格式
            report_filename = "fits_check_report.txt"
            if self.config.has_option('Output', 'report_filename'):
                template = self.config.get('Output', 'report_filename')
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                report_filename = template.replace('{timestamp}', timestamp)

            # 从配置文件读取报告目录
            report_dir = Path('.')
            if self.config.has_option('Paths', 'report_directory'):
                dir_path = self.config.get('Paths', 'report_directory')
                if dir_path:
                    report_dir = Path(dir_path)
                    report_dir.mkdir(parents=True, exist_ok=True)

            report_file = report_dir / report_filename
            with open(report_file, 'w', encoding='utf-8') as f:
                f.write(report)
            print(f"\n报告已保存到: {report_file.absolute()}")


def main():
    """主函数"""
    parser = argparse.ArgumentParser(
        description='FITS图像文件检查工具',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python fits_checker.py                    # 使用默认目录 F:\\template
  python fits_checker.py -d D:\\fits_data   # 指定检查目录
  python fits_checker.py --no-save          # 不保存报告文件
  python fits_checker.py -c custom.ini      # 使用自定义配置文件
        """
    )

    parser.add_argument(
        '-d', '--directory',
        default=None,
        help='要检查的目录路径 (默认: F:\\template 或配置文件中的设置)'
    )

    parser.add_argument(
        '-c', '--config',
        default=None,
        help='配置文件路径 (默认: config.ini)'
    )

    parser.add_argument(
        '--no-save',
        action='store_true',
        help='不保存报告到文件'
    )

    args = parser.parse_args()

    # 确定检查目录
    check_dir = r'F:\template'
    if args.directory:
        check_dir = args.directory
    else:
        # 尝试从配置文件读取
        config = configparser.ConfigParser()
        config_file = args.config if args.config else 'config.ini'
        if Path(config_file).exists():
            config.read(config_file, encoding='utf-8')
            if config.has_option('Paths', 'check_directory'):
                check_dir = config.get('Paths', 'check_directory')

    checker = FITSChecker(check_dir, config_file=args.config)
    checker.run(save_report=not args.no_save)


if __name__ == '__main__':
    main()

